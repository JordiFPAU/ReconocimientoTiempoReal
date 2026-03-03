# Usar una imagen de Python ligera y oficial.
FROM python:3.9-slim

# --- ¡COMIENZA LA CORRECCIÓN! ---
# Instalar las dependencias de sistema necesarias para OpenCV
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1-mesa-glx \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
# --- ¡FIN DE LA CORRECCIÓN! ---

WORKDIR /app

# Copiar solo el requirements.txt primero para aprovechar la caché de Docker
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copiar el resto del código de la aplicación
COPY . .

# El comando para ejecutar el script directamente con Python
CMD ["python3", "process_frames_spark.py"]