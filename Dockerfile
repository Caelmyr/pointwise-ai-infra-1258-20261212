FROM python:3.11-slim
WORKDIR /opt/tiletrace
COPY src/ /opt/tiletrace/src/
ENV PYTHONPATH=/opt/tiletrace/src PYTHONDONTWRITEBYTECODE=1 TILETRACE_DB=/ledger/tiletrace.sqlite
RUN mkdir -p /ledger
EXPOSE 25020
CMD ["python3", "-m", "tiletrace", "serve", "--host", "0.0.0.0", "--port", "25020"]
