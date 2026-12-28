# The public website. It plays recorded runs and never uses an AI key.
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY run.py ./
COPY agents ./agents
COPY content ./content
COPY data ./data
COPY network ./network
COPY recordings ./recordings
COPY scenarios ./scenarios
COPY site ./site
# A busy or slow computer must not change a result, so submitted code gets more than the usual 2 seconds.
ENV SANDBOX_SECONDS=10
CMD ["python", "run.py", "serve", "--public", "--replay"]
