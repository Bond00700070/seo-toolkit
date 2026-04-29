FROM python:3.12-slim

WORKDIR /app

# System deps for lxml and friends
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libxml2-dev \
    libxslt1-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps first for better layer caching
COPY pyproject.toml README.md ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir \
    "fastapi>=0.110" \
    "uvicorn[standard]>=0.27" \
    "httpx>=0.27" \
    "beautifulsoup4>=4.12" \
    "lxml>=5.1" \
    "scikit-learn>=1.4" \
    "numpy>=1.26" \
    "jinja2>=3.1" \
    "pydantic>=2.6" \
    "sqlalchemy>=2.0" \
    "aiosqlite>=0.19" \
    "python-multipart>=0.0.9" \
    "typer>=0.12" \
    "rich>=13.7" \
    "textstat>=0.7" \
    "tldextract>=5.1"

COPY seo_toolkit ./seo_toolkit
RUN pip install --no-cache-dir -e .

EXPOSE 8000
ENV PYTHONUNBUFFERED=1

CMD ["uvicorn", "seo_toolkit.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
