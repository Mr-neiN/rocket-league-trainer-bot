# Runs the bots in simulated physics. Rocket League itself cannot run in a
# container, so to play against them use install.cmd on Windows.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt requirements-tests.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-tests.txt
COPY . .
RUN useradd --create-home player
USER player

CMD ["python", "tests/demo.py"]
