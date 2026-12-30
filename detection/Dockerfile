# The detection in one image: small, with only what it needs. Models are made from their makers' files while building (first stage).
# Build it in the folder above: docker build -f detection/Dockerfile .
# Library and driver versions: the ones this detection has run on. Newer ones exist; change them only together with a test on real hardware.
FROM docker.io/ultralytics/ultralytics:8.4.231-cpu@sha256:d4f6ef1c07e5ace052d9f58d8ff40ac56f18e03238f923ccb9c12b0b0ceb73af AS models
WORKDIR /build
COPY detection/fetch.py detection/build_models.py ./
COPY detection/downloads /build/downloads
RUN python fetch.py /build/downloads /build/in && pip install -q --no-cache-dir transformers==5.27.0 && python build_models.py /build/in /build/out --shared

FROM docker.io/library/python:3.11-slim-trixie
# NPU and graphics chip: Intel's own packages. Without such hardware the detection runs on the processor.
RUN set -e; apt-get update -q; apt-get install -y -q --no-install-recommends curl ca-certificates libtbb12 ocl-icd-libopencl1 fonts-dejavu-core; \
    mkdir /tmp/d; cd /tmp/d; N=https://github.com/intel; \
    for u in \
      https://github.com/oneapi-src/level-zero/releases/download/v1.28.2/level-zero_1.28.2+u22.04_amd64.deb \
      $N/linux-npu-driver/releases/download/v1.19.0/intel-driver-compiler-npu_1.19.0.20250707-16111289554_ubuntu22.04_amd64.deb \
      $N/linux-npu-driver/releases/download/v1.19.0/intel-level-zero-npu_1.19.0.20250707-16111289554_ubuntu22.04_amd64.deb \
      $N/compute-runtime/releases/download/26.14.37833.4/libigdgmm12_22.9.0_amd64.deb \
      $N/compute-runtime/releases/download/26.14.37833.4/intel-opencl-icd_26.14.37833.4-0_amd64.deb \
      $N/intel-graphics-compiler/releases/download/v2.32.7/intel-igc-opencl-2_2.32.7+21184_amd64.deb \
      $N/intel-graphics-compiler/releases/download/v2.32.7/intel-igc-core-2_2.32.7+21184_amd64.deb; \
    do curl -fsSLO --retry 3 "$u"; done; \
    apt-get install -y -q --no-install-recommends ./*.deb; \
    cd /; rm -rf /tmp/d /var/lib/apt/lists/*; apt-get purge -y -q curl; apt-get autoremove -y -q
COPY detection/requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt
COPY --from=models /build/out /models
COPY detection/learned/cat /models/cat
COPY detection/*.py /app/
COPY custom_components/cctv_detection /integration/cctv_detection
WORKDIR /app
ENV OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
VOLUME /data
STOPSIGNAL SIGTERM
LABEL org.opencontainers.image.source=https://github.com/mayerwin/HA-Reolink-Better-Detection org.opencontainers.image.licenses=AGPL-3.0-only
CMD ["python3", "-u", "/app/start.py"]
