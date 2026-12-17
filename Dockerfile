FROM python:3.11-slim AS tools
ARG BILIUP_VERSION=v1.3.8
RUN \
  set -eux; \
  apt-get update; \
  apt-get install -y --no-install-recommends vim git g++ curl unzip xz-utils; \
  curl -fL https://github.com/tickstep/aliyunpan/releases/download/v0.4.0/aliyunpan-v0.4.0-linux-amd64.zip -o /tmp/aliyunpan.zip; \
  unzip /tmp/aliyunpan.zip -d /opt && mv /opt/aliyunpan-v0.4.0-linux-amd64 /opt/aliyunpan; \
  arch="$(uname -m)"; \
  case "$arch" in \
    x86_64) biliup_asset="biliupR-${BILIUP_VERSION}-x86_64-linux-musl.tar.xz" ;; \
    aarch64|arm64) biliup_asset="biliupR-${BILIUP_VERSION}-aarch64-linux.tar.xz" ;; \
    *) echo "Unsupported arch: $arch" >&2; exit 1 ;; \
  esac; \
  curl -fL "https://github.com/biliup/biliup/releases/download/${BILIUP_VERSION}/${biliup_asset}" -o /tmp/biliup.tar.xz; \
  mkdir -p /opt/biliup; \
  tar -xJf /tmp/biliup.tar.xz -C /opt/biliup --strip-components=1; \
  chmod +x /opt/biliup/biliup


FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
# WITH_DOUYIN=false 构建精简镜像（不含 Chrome 及 X 依赖，小约 400MB）：
# 抖音投稿功能不可用，其余功能不受影响；事后可容器内 patchright install --with-deps chromium 补齐。
ARG WITH_DOUYIN=true
RUN  set -eux; \
     apt-get update; \
     apt-get install -y --no-install-recommends ffmpeg; \
     pip3 install --no-cache-dir -r requirements.txt; \
     if [ "$WITH_DOUYIN" = "true" ]; then \
       patchright install --with-deps chromium; \
     fi
COPY luboman ./luboman
RUN mkdir bin && ls -a

COPY --from=tools --chmod=777 /opt/aliyunpan/aliyunpan /usr/bin/aliyunpan
COPY --from=tools --chmod=755 /opt/biliup/biliup /usr/bin/biliup
#COPY --from=tools --chmod=777 /usr/bin/ffmpeg /usr/bin/ffmpeg

RUN pwd && ls -a

WORKDIR /app/luboman
ENV TZ=Asia/Shanghai
ENV PYTHONPATH="/app"
EXPOSE 5005/tcp
VOLUME /data
VOLUME /root/.bypy
ENTRYPOINT ["python", "async_main.py"]
