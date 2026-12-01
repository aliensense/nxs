# NXS host bridge: decode samples over any wire, print pretty or JSON.
# One Dockerfile, slim per-transport variants via --build-arg EXTRA; the
# build context is this directory.
#   docker build -t nxs:i2c .
#   docker build --build-arg EXTRA='[cyphal]' -t nxs:cyphal .
# Multi-arch (arm64 Jetson + amd64):
#   docker buildx build --platform linux/arm64,linux/amd64 \
#       --build-arg EXTRA='[cyphal]' -t <registry>/nxs:cyphal --push .
# Run:
#   docker run --rm --device /dev/i2c-2 nxs:i2c --transport i2c --bus /dev/i2c-2
#   docker run --rm --device /dev/ttyUSB0 nxs:cyphal --transport cyphal-serial \
#       --port /dev/ttyUSB0 --format json
# This image ships no ROS: pipe `--format json` into a ROS container, or
# pip-install nxs into a ROS image and run `nxs ros2` there.
FROM python:3.12-slim

# Empty for the I2C image; '[cyphal]' adds the serial port package the
# Cyphal/serial link needs. Neither build apt-installs anything.
ARG EXTRA=

WORKDIR /opt/nxs
COPY . .
RUN pip install --no-cache-dir ".${EXTRA}"

ENTRYPOINT ["python", "-m", "nxs.personality.container"]
CMD ["--help"]
