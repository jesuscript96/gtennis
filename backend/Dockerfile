ARG PYTHON_VERSION=3.14-slim

FROM python:${PYTHON_VERSION}

ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

# install psycopg2 dependencies, and pango/harfbuzz for WeasyPrint (informes en PDF).
RUN apt-get update && apt-get install -y \
    libpq-dev \
    gcc \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libharfbuzz-subset0 \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /code

WORKDIR /code

COPY requirements.txt /tmp/requirements.txt
RUN set -ex && \
    pip install --upgrade pip && \
    pip install -r /tmp/requirements.txt && \
    rm -rf /root/.cache/
# Notas de voz de WhatsApp: el modelo de Whisper va dentro de la imagen, así
# no se baja de internet cada vez que arranca una máquina.
ENV WHISPER_MODELO=/modelos/whisper-small
RUN python -c "from faster_whisper import download_model; download_model('small', output_dir='/modelos/whisper-small')"

COPY . /code

ENV SECRET_KEY "EJahn17q9fMztUUljVEy6kuuSUUBy9GTDj7QLHTrQ0VCVNBPgk"
RUN python manage.py collectstatic --noinput

EXPOSE 8000

CMD ["gunicorn","--bind",":8000","--workers","2","config.wsgi"]
