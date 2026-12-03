# anri-service

**Asynchronous NLP Review Intelligence Service** — Servicio distribuido y asíncrono para el análisis de sentimiento por lotes de reseñas de clientes (escala 1–5 estrellas).

## Arquitectura
- **Nginx**: Proxy inverso y único punto de entrada (puerto 80).
- **Flask + Gunicorn**: API REST autenticada para envío de lotes, consulta de progreso e historial.
- **Redis**: Cola de trabajos (`rpush`/`blpop`) y seguimiento de estado en tiempo real.
- **Worker NLP (ONNX Runtime)**: Procesamiento paralelo multihilo compartiendo un modelo multilingüe cuantizado en memoria.
- **MariaDB**: Persistencia del historial de trabajos completados.
- **CLI (`click`)**: Cliente de línea de comandos para enviar lotes y monitorizar tareas.
