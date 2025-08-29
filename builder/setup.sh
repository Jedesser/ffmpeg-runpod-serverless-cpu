#!/bin/bash
set -e

# Обновляем систему и устанавливаем необходимые утилиты
apt-get update && apt-get upgrade -y
apt-get install -y --no-install-recommends \
    curl \
    git \
    wget \
    openssh-server

# Чистим кэш apt
apt-get autoremove -y
apt-get clean -y
rm -rf /var/lib/apt/lists/*