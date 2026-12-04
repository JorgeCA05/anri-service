import json
import os
import threading
import time
import redis

from modelo_nlp import AnalizadorSentimientoONNX

# Sección 1.4: variables de entorno (localhost por defecto en desarrollo)
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
DELAY_SEGUNDOS = float(os.getenv("DELAY_SEGUNDOS", "2.0"))
COLA_TRABAJOS = "trabajos"

# Pool de conexiones compartido entre hilos sin timeout de lectura para blpop()
redis_client = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    db=0,
    socket_timeout=None,
    socket_keepalive=True,
)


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

        # Actualizamos progreso parcial (el 100% se escribe tras guardar el resultado)
        if i < total:
            porcentaje = int((i / total) * 100)
            redis_client.set(f"trabajo:{job_id}:progreso", str(porcentaje))

    # Sección 1.3: lista de enteros -> cadena separada por espacios con map()
    resultado_str = " ".join(map(str, resultados))
    redis_client.set(f"trabajo:{job_id}:resultado", resultado_str)
    redis_client.set(f"trabajo:{job_id}:progreso", "100")

    print(f"[{hilo}] Trabajo {job_id} COMPLETADO -> Resultado: {resultados}")


def main():
    print(f"[WORKER] Conectando a Redis en {REDIS_HOST}:{REDIS_PORT}...")
    redis_client.ping()
    print("[WORKER] Conexión a Redis correcta.")

    # Cargamos el modelo una única vez antes del bucle
    analizador = AnalizadorSentimientoONNX()
    print(f"[WORKER] Esperando trabajos en la cola '{COLA_TRABAJOS}'...")

    while True:
        try:
            # Sección 1.1: blpop devuelve (nombre_cola, valor_bytes)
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
