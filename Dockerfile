# Используем базовый образ без GPU
FROM runpod/base:0.6.1

# Копируем и выполняем скрипт установки системных утилит
COPY builder/setup.sh /setup.sh
RUN bash /setup.sh && rm /setup.sh

# Копируем файл зависимостей и устанавливаем Python-библиотеки
COPY builder/requirements.txt /requirements.txt
RUN python3.11 -m pip install --upgrade pip && \
    python3.11 -m pip install -r /requirements.txt --no-cache-dir && \
    rm /requirements.txt

# Устанавливаем FFmpeg для CPU-рендеринга
RUN apt-get update && apt-get install -y ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Копируем код хендлера
ADD src/ /app/
WORKDIR /app

# Запускаем хендлер
CMD ["python3.11","-u","handler.py"]
