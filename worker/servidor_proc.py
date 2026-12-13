import json
import os
import threading
import time
import pymysql
import redis

from modelo_nlp import AnalizadorSentimientoONNX

# Variables de entorno (valores por defecto para desarrollo local)
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
DELAY_SEGUNDOS = float(os.getenv("DELAY_SEGUNDOS", "2.0"))
COLA_TRABAJOS = "trabajos"

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_USER = os.getenv("DB_USER", "anri_user")
DB_PASSWORD = os.getenv("DB_PASSWORD", "anri_pass")
DB_NAME = os.getenv("DB_NAME", "anri_db")

# Pool de conexiones compartido entre hilos sin timeout de lectura para blpop()
redis_client = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    db=0,
    socket_timeout=None,
    socket_keepalive=True,
)


def guardar_en_historial(job_id: str, producto: str, num_resenas: int, resultado_str: str, nota_media: float):
    """Abre una conexión propia del hilo y guarda el trabajo finalizado en MariaDB."""
    conn = None
    try:
        conn = pymysql.connect(
            host=DB_HOST,
            port=DB_PORT,
            user=DB_USER,
            password=DB_PASSWORD,
            database=DB_NAME,
            charset="utf8mb4",
            connect_timeout=5,
        )
        with conn.cursor() as cursor:
            sql = """
                INSERT INTO historial_trabajos (job_id, producto, num_resenas, resultado, nota_media)
                VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    resultado = VALUES(resultado),
                    nota_media = VALUES(nota_media)
            """
            cursor.execute(sql, (job_id, producto, num_resenas, resultado_str, nota_media))
        conn.commit()
    finally:
        if conn is not None:
            conn.close()


def procesar_trabajo(job_id: str, analizador: AnalizadorSentimientoONNX):
    """Atiende un trabajo completo en un hilo independiente."""
    hilo = threading.current_thread().name
    print(f"[{hilo}] Iniciando trabajo {job_id}")

    entrada_raw = redis_client.get(f"trabajo:{job_id}:entrada")
    if entrada_raw is None:
        print(f"[{hilo}] ERROR: No se encontraron datos de entrada para {job_id}")
        return

    datos = json.loads(entrada_raw.decode("utf-8"))
    producto = datos.get("producto", "Sin especificar")
    resenas = datos.get("resenas", [])
    total = len(resenas)

    if total == 0:
        print(f"[{hilo}] ERROR: Lista de reseñas vacía para {job_id}")
        return

    print(f"[{hilo}] Producto: '{producto}' | Total reseñas: {total}")

    resultados = []
    for i, texto in enumerate(resenas, start=1):
        estrellas = analizador.predecir_estrellas(texto)
        resultados.append(estrellas)
        print(f"[{hilo}] {job_id[:8]}... -> Reseña {i}/{total}: {estrellas} estrellas")

        if DELAY_SEGUNDOS > 0:
            time.sleep(DELAY_SEGUNDOS)

        if i < total:
            porcentaje = int((i / total) * 100)
            redis_client.set(f"trabajo:{job_id}:progreso", str(porcentaje))

    # Guardamos resultado en Redis y persistimos en MariaDB antes de marcar el 100%
    resultado_str = " ".join(map(str, resultados))
    nota_media = round(sum(resultados) / total, 2)
    redis_client.set(f"trabajo:{job_id}:resultado", resultado_str)

    try:
        guardar_en_historial(job_id, producto, total, resultado_str, nota_media)
        print(f"[{hilo}] Trabajo {job_id} guardado en MariaDB (nota media: {nota_media:.2f})")
    except pymysql.MySQLError as e:
        print(f"[{hilo}] AVISO: No se pudo guardar {job_id} en MariaDB: {e}")

    redis_client.set(f"trabajo:{job_id}:progreso", "100")
    print(f"[{hilo}] Trabajo {job_id} COMPLETADO -> Resultado: {resultados}")


def main():
    print(f"[WORKER] Conectando a Redis en {REDIS_HOST}:{REDIS_PORT}...")
    redis_client.ping()
    print("[WORKER] Conexión a Redis correcta.")

    analizador = AnalizadorSentimientoONNX()
    print(f"[WORKER] Esperando trabajos en la cola '{COLA_TRABAJOS}'...")

    while True:
        try:
            job_id = redis_client.blpop(COLA_TRABAJOS)[1].decode("utf-8")
        except redis.exceptions.TimeoutError:
            continue

        print(f"[WORKER] Nuevo trabajo recibido: {job_id}")

        hilo = threading.Thread(
            target=procesar_trabajo,
            args=(job_id, analizador),
            daemon=True,
        )
        hilo.start()


if __name__ == "__main__":
    main()
