# RiskScribe: Next.js UI + Python 3.12 pipeline (riskscribe_supplement) in one image.
FROM python:3.12-slim
COPY --from=node:20-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:20-bookworm-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && apt-get update && apt-get install -y --no-install-recommends libpq5 curl libcairo2 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY riskscribe_supplement/ riskscribe_supplement/
RUN pip install --no-cache-dir -r riskscribe_supplement/requirements.txt \
 && pip install --no-cache-dir -e riskscribe_supplement
COPY backend/ backend/

COPY frontend/package.json frontend/package-lock.json frontend/
RUN cd frontend && npm ci
COPY frontend/ frontend/
ARG NEXT_PUBLIC_BASE_PATH=
ARG NEXT_PUBLIC_MAP_URL=
ARG NEXT_PUBLIC_HUB_URL=
ENV NEXT_PUBLIC_BASE_PATH=$NEXT_PUBLIC_BASE_PATH NEXT_PUBLIC_MAP_URL=$NEXT_PUBLIC_MAP_URL NEXT_PUBLIC_HUB_URL=$NEXT_PUBLIC_HUB_URL
RUN cd frontend && npm run build

ENV PIPELINE_PYTHON=/usr/local/bin/python NODE_ENV=production PORT=3002
WORKDIR /app/frontend
EXPOSE 3002
CMD ["npm", "start", "--", "-p", "3002"]
