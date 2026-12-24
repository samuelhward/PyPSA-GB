FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt fusion_today/
RUN pip install --no-cache-dir -r fusion_today/requirements.txt
COPY . fusion_today/
RUN useradd --create-home app && mkdir /out && chown app /out
USER app
ENTRYPOINT ["python", "-m", "fusion_today"]
CMD ["run", "--out", "/out"]
