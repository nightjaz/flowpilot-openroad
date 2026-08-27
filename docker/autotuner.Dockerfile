FROM openroad/orfs@sha256:6b279bd4f039c2224e03a94795511a43d69fc9665f4fe33381172cf49d0ce627

USER root
COPY docker/autotuner-requirements.txt /tmp/autotuner-requirements.txt
RUN python3 -m pip install --no-cache-dir \
      torch==2.2.2 --index-url https://download.pytorch.org/whl/cpu && \
    python3 -m pip install --no-cache-dir -r /tmp/autotuner-requirements.txt && \
    rm /tmp/autotuner-requirements.txt

ENV PYTHONUNBUFFERED=1
