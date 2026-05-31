# Use the official Playwright Python image — has all Chromium system deps pre-installed
FROM mcr.microsoft.com/playwright/python:v1.52.0-noble

WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install Playwright's Chromium browser
RUN playwright install chromium

# Copy app source (cert.pem / key.pem are excluded via .dockerignore — Railway does SSL at the edge)
COPY server.py .
COPY public/ public/

# Railway sets PORT at runtime; default to 8080 here as a safe cloud default
ENV PORT=8080

EXPOSE 8080

CMD ["python3", "server.py"]
