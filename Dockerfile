FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY claude_local_proxy.py /app/claude_local_proxy.py

EXPOSE 11433

CMD ["python", "claude_local_proxy.py"]
