import csv
from functools import wraps
import hmac
import io
import json
import os
import uuid
import pymysql
from pymysql.cursors import DictCursor
import redis
from flask import Flask, Response, jsonify, request
from werkzeug.exceptions import BadRequest

app = Flask(__name__)

# Variables de entorno (valores por defecto para desarrollo local)
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
API_USER = os.getenv("API_USER", "admin")
API_PASSWORD = os.getenv("API_PASSWORD", "anri2026")
COLA_TRABAJOS = "trabajos"

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_USER = os.getenv("DB_USER", "anri_user")
DB_PASSWORD = os.getenv("DB_PASSWORD", "anri_pass")
DB_NAME = os.getenv("DB_NAME", "anri_db")

redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0)


def conectar_db():
    return pymysql.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        charset="utf8mb4",
        cursorclass=DictCursor,
        connect_timeout=5,
    )


# --- Autenticación HTTP Basic ---

def requiere_auth(f):
    @wraps(f)
    def decorador(*args, **kwargs):
        auth = request.authorization
        if (
            not auth
            or not auth.username
            or not auth.password
            or not hmac.compare_digest(auth.username, API_USER)
            or not hmac.compare_digest(auth.password, API_PASSWORD)
        ):
            respuesta = jsonify({
                "error": "Autenticación requerida. Proporciona credenciales HTTP Basic válidas."
            })
            respuesta.status_code = 401
            respuesta.headers["WWW-Authenticate"] = 'Basic realm="ANRI API"'
            return respuesta
        return f(*args, **kwargs)

    return decorador


# --- Manejadores globales de error en JSON ---

@app.errorhandler(400)
def error_peticion_invalida(e):
    return jsonify({"error": "Solicitud mal formada. Revisa la sintaxis y el formato JSON."}), 400


@app.errorhandler(404)
def error_no_encontrado(e):
    return jsonify({"error": "Ruta o recurso no encontrado. Comprueba la URL solicitada."}), 404


@app.errorhandler(405)
def error_metodo_no_permitido(e):
    return jsonify({"error": f"Método HTTP '{request.method}' no permitido en esta ruta."}), 405


@app.errorhandler(500)
def error_interno(e):
    return jsonify({"error": "Error interno inesperado en el servidor."}), 500


# --- Endpoints de la API ---

@app.route("/api/v1/trabajos", methods=["POST"])
@requiere_auth
def crear_trabajo():
    """Recibe un lote de reseñas, valida el formato, genera un UUID y encola en Redis."""
    if not request.is_json:
        return jsonify({
            "error": "La petición debe incluir la cabecera 'Content-Type: application/json'."
        }), 400

    try:
        datos = request.get_json()
    except BadRequest:
        return jsonify({
            "error": "Error de sintaxis en el cuerpo JSON. Revisa llaves, comas y comillas."
        }), 400

    if not isinstance(datos, dict):
        return jsonify({
            "error": "El cuerpo debe ser un objeto JSON con el campo 'resenas'."
        }), 400

    if "resenas" not in datos:
        return jsonify({"error": "Falta el campo obligatorio 'resenas'."}), 400

    resenas = datos["resenas"]
    if not isinstance(resenas, list) or len(resenas) == 0:
        return jsonify({
            "error": "El campo 'resenas' debe ser una lista JSON con al menos una reseña."
        }), 400

    for indice, texto in enumerate(resenas, start=1):
        if not isinstance(texto, str) or not texto.strip():
            return jsonify({
                "error": f"La reseña en la posición {indice} debe ser una cadena de texto no vacía."
            }), 400

    producto = datos.get("producto", "Producto sin especificar")
    if not isinstance(producto, str) or not producto.strip():
        return jsonify({
            "error": "El campo 'producto' debe ser una cadena de texto no vacía."
        }), 400

    job_id = str(uuid.uuid4())
    payload_entrada = {
        "producto": producto.strip(),
        "resenas": [r.strip() for r in resenas],
    }

    try:
        redis_client.set(
            f"trabajo:{job_id}:entrada",
            json.dumps(payload_entrada, ensure_ascii=False),
        )
        redis_client.set(f"trabajo:{job_id}:progreso", "0")
        redis_client.rpush(COLA_TRABAJOS, job_id)
    except redis.RedisError:
        return jsonify({
            "error": "No se pudo conectar con la cola de trabajos (Redis). Inténtalo más tarde."
        }), 503

    print(f"[API] Trabajo creado y encolado: {job_id} ({len(resenas)} reseñas)")

    return jsonify({
        "job_id": job_id,
        "url_estado": f"/api/v1/trabajos/{job_id}",
    }), 202


@app.route("/api/v1/trabajos/<job_id>", methods=["GET"])
@requiere_auth
def consultar_estado(job_id):
    """Consulta el progreso en Redis y, al llegar al 100%, devuelve la lista de enteros."""
    try:
        progreso_raw = redis_client.get(f"trabajo:{job_id}:progreso")
    except redis.RedisError:
        return jsonify({
            "error": "No se pudo conectar con Redis para consultar el estado del trabajo."
        }), 503

    if progreso_raw is None:
        return jsonify({
            "error": f"No existe ningún trabajo con ID '{job_id}'."
        }), 404

    progreso = int(progreso_raw.decode("utf-8"))

    if progreso < 100:
        return jsonify({
            "job_id": job_id,
            "progreso": progreso,
        }), 200

    try:
        resultado_raw = redis_client.get(f"trabajo:{job_id}:resultado")
    except redis.RedisError:
        return jsonify({
            "error": "No se pudo recuperar el resultado desde Redis."
        }), 503

    if resultado_raw is None:
        return jsonify({
            "error": "El trabajo alcanzó el 100%, pero el resultado no está disponible."
        }), 500

    resultado_str = resultado_raw.decode("utf-8")
    resultado_lista = list(map(int, resultado_str.split()))

    return jsonify({
        "job_id": job_id,
        "progreso": 100,
        "resultado": resultado_lista,
    }), 200


@app.route("/api/v1/trabajos/<job_id>/csv", methods=["GET"])
@requiere_auth
def descargar_trabajo_csv(job_id):
    """Exporta las reseñas y puntuaciones de un trabajo finalizado en formato CSV."""
    try:
        progreso_raw = redis_client.get(f"trabajo:{job_id}:progreso")
    except redis.RedisError:
        return jsonify({
            "error": "No se pudo conectar con Redis para exportar el trabajo."
        }), 503

    if progreso_raw is None:
        return jsonify({
            "error": f"No existe ningún trabajo con ID '{job_id}'."
        }), 404

    progreso = int(progreso_raw.decode("utf-8"))
    if progreso < 100:
        return jsonify({
            "error": f"El trabajo '{job_id}' sigue en curso ({progreso}%). Espera a que finalice para descargar el CSV."
        }), 409

    try:
        entrada_raw = redis_client.get(f"trabajo:{job_id}:entrada")
        resultado_raw = redis_client.get(f"trabajo:{job_id}:resultado")
    except redis.RedisError:
        return jsonify({
            "error": "No se pudieron recuperar los datos del trabajo desde Redis."
        }), 503

    if entrada_raw is None or resultado_raw is None:
        return jsonify({
            "error": "Los datos completos del trabajo no están disponibles para exportar."
        }), 500

    datos = json.loads(entrada_raw.decode("utf-8"))
    producto = datos.get("producto", "Sin especificar")
    resenas = datos.get("resenas", [])
    puntuaciones = list(map(int, resultado_raw.decode("utf-8").split()))

    salida = io.StringIO()
    writer = csv.writer(salida)
    writer.writerow(["indice", "producto", "resena", "estrellas"])
    for idx, (texto, estrellas) in enumerate(zip(resenas, puntuaciones), start=1):
        writer.writerow([idx, producto, texto, estrellas])

    return Response(
        salida.getvalue(),
        status=200,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="trabajo_{job_id[:8]}.csv"'},
    )


@app.route("/api/v1/historial", methods=["GET"])
@requiere_auth
def consultar_historial():
    """Devuelve el historial de trabajos completados almacenados en MariaDB."""
    conn = None
    try:
        conn = conectar_db()
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT job_id, producto, num_resenas, resultado, nota_media, fecha_completado
                FROM historial_trabajos
                ORDER BY fecha_completado DESC
                """
            )
            filas = cursor.fetchall()
    except pymysql.MySQLError:
        return jsonify({
            "error": "No se pudo consultar el historial en la base de datos MariaDB."
        }), 503
    finally:
        if conn is not None:
            conn.close()

    historial = []
    for fila in filas:
        fecha = fila["fecha_completado"]
        historial.append({
            "job_id": fila["job_id"],
            "producto": fila["producto"],
            "num_resenas": fila["num_resenas"],
            "resultado": list(map(int, fila["resultado"].split())),
            "nota_media": float(fila["nota_media"]),
            "fecha_completado": fecha.strftime("%Y-%m-%d %H:%M:%S") if fecha else None,
        })

    return jsonify({
        "total": len(historial),
        "historial": historial,
    }), 200


@app.route("/api/v1/historial/csv", methods=["GET"])
@requiere_auth
def descargar_historial_csv():
    """Exporta todo el historial de MariaDB en un archivo CSV."""
    conn = None
    try:
        conn = conectar_db()
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT job_id, producto, num_resenas, nota_media, resultado, fecha_completado
                FROM historial_trabajos
                ORDER BY fecha_completado DESC
                """
            )
            filas = cursor.fetchall()
    except pymysql.MySQLError:
        return jsonify({
            "error": "No se pudo exportar el historial desde MariaDB."
        }), 503
    finally:
        if conn is not None:
            conn.close()

    salida = io.StringIO()
    writer = csv.writer(salida)
    writer.writerow(["job_id", "producto", "num_resenas", "nota_media", "resultado", "fecha_completado"])
    for fila in filas:
        fecha = fila["fecha_completado"]
        writer.writerow([
            fila["job_id"],
            fila["producto"],
            fila["num_resenas"],
            f"{float(fila['nota_media']):.2f}",
            fila["resultado"],
            fecha.strftime("%Y-%m-%d %H:%M:%S") if fecha else "",
        ])

    return Response(
        salida.getvalue(),
        status=200,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="historial_anri.csv"'},
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
