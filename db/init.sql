CREATE TABLE IF NOT EXISTS historial_trabajos (
    job_id VARCHAR(36) PRIMARY KEY,
    producto VARCHAR(255) NOT NULL,
    num_resenas INT NOT NULL,
    resultado TEXT NOT NULL,
    nota_media DECIMAL(3,2) NOT NULL,
    fecha_completado TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
