# The embed service: bge-m3 int8 ONNX on CPU. The model is not in the image; mount it at /models
# after `recallfold embed-download --dir models/bge-m3`.
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[embed]"
EXPOSE 18882
CMD ["recallfold", "embed-serve", "--dir", "/models", "--host", "0.0.0.0", "--port", "18882", "--threads", "2"]
