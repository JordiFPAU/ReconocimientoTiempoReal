# La primera línea DEBE ser FROM
FROM python:3.9-slim

# AHORA sí, podemos poner el truco anti-caché y el resto de las instrucciones
ARG CACHE_BUSTER
ENV CACHE_BUSTER=${CACHE_BUSTER}

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]