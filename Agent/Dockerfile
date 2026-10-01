# Compliance Scanner Agent — OCR(RapidOCR) + LLM/RAG 合规审查服务
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    AGENT_DATA_DIR=/srv/data

WORKDIR /srv

# opencv（RapidOCR 依赖）运行库 + 多语种字体（demo 图渲染：英文/中文）
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
        fonts-dejavu-core \
        fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 应用代码 + 法规知识库（references/）+ 报告渲染器（scripts/）
COPY app ./app
COPY references ./references
COPY assets ./assets
COPY scripts ./scripts
COPY SKILL.md ./SKILL.md

RUN mkdir -p /srv/data
VOLUME ["/srv/data"]

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
