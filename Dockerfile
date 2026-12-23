FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir flask requests gunicorn
COPY app.py widget_report.py ./
COPY templates templates
COPY static static
EXPOSE 8095
CMD ["gunicorn","--bind","0.0.0.0:8095","--workers","1","--threads","4","app:app"]
