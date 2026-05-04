FROM python:3.10-slim

WORKDIR /app

# 安装系统依赖（pdfplumber 等可能需要）
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# 先复制依赖文件，利用 Docker 层缓存
COPY requirements.txt .

RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

# 复制项目代码（.dockerignore 已过滤不需要的文件）
COPY . .

# 创建上传临时目录
RUN mkdir -p temp_uploads

EXPOSE 8501

CMD ["streamlit", "run", "ui/streamlit_app.py", "--server.port", "8501", "--server.address", "0.0.0.0"]
