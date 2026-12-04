# Best Nest Camera: go2rtc (official source + the patches in patches/) and the event recorder.
ARG BUILD_FROM=ghcr.io/home-assistant/aarch64-base:3.20

FROM golang:1.24-alpine AS go2rtc
# The go2rtc commit the patches apply to (upstream master, 2026-07-13).
ARG GO2RTC_COMMIT=c245815e75e2a5fd60b4290f12bfc04e55a984d3
RUN apk add --no-cache git
WORKDIR /src
RUN git init -q . && git remote add origin https://github.com/AlexxIT/go2rtc.git \
 && git fetch -q --depth 1 origin "$GO2RTC_COMMIT" && git checkout -q FETCH_HEAD
COPY patches /patches
RUN for p in /patches/*.patch; do git apply --whitespace=nowarn "$p" || exit 1; done
RUN CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /go2rtc .

FROM $BUILD_FROM
RUN apk add --no-cache ffmpeg tzdata ca-certificates curl jq busybox-extras python3 py3-aiohttp py3-pillow font-inter
COPY --from=go2rtc /go2rtc /usr/local/bin/go2rtc
COPY rootfs /
RUN chmod +x /usr/local/bin/* /www/cgi-bin/*
CMD ["/usr/local/bin/run.sh"]
