FROM amr-registry.caas.intel.com/manufacturing-python/python:3.13-ubuntu24.04

ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=Asia/Ho_Chi_Minh

COPY krb5.conf /etc/krb5.conf

RUN apt-get update -y \
    && apt-get install -y --no-install-recommends krb5-user aspnetcore-runtime-8.0 tzdata \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN python -m pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -i https://devpi.intel.com/general/pyuber pyuber \
    && pip install --no-cache-dir -r /app/requirements.txt

COPY . /app
RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 8007

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["python", "app.py"]
