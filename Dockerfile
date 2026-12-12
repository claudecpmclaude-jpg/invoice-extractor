FROM python:3.13-slim AS build
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.13-slim
RUN useradd --create-home --uid 10001 app
COPY --from=build /install /usr/local
WORKDIR /data
RUN chown app /data
USER app
ENV INVOICEX_DATABASE_URL=sqlite:////data/invoices.db
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["invoicex", "serve", "--host", "0.0.0.0", "--port", "8000"]
