import json
import os
import uuid
import redis
from flask import Flask, jsonify, request
from werkzeug.exceptions import BadRequest

app = Flask(__name__)

# Sección 1.4: variable de entorno (localhost por defecto en desarrollo)
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
COLA_TRABAJOS = "trabajos"

redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0)


# --- Manejadores globales: garantizan que CUALQUIER error salga siempre en JSON ---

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

    # Sección 1.2: generar identificador único universal
    job_id = str(uuid.uuid4())
    payload_entrada = {
        "producto": producto.strip(),
        "resenas": [r.strip() for r in resenas],
    }

    try:
        # Guardamos entrada y progreso inicial ANTES de encolar el job_id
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

    # Sección 1.3: reconstruir lista de enteros desde la cadena con split() y map()
    resultado_str = resultado_raw.decode("utf-8")
    resultado_lista = list(map(int, resultado_str.split()))

    return jsonify({
        "job_id": job_id,
        "progreso": 100,
        "resultado": resultado_lista,
    }), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
