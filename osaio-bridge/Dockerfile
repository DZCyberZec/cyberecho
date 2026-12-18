# osaio-ha bridge (github.com/Davitekk/osaio-ha, tag v0.2 = 5aeb46d): upstream cloud/signaling/media/compactsdp.go
# unchanged; main.go replaced by CyberEcho (one login, on-demand sessions, snapshots, control API on 127.0.0.1:8601).
FROM golang:1.27-alpine AS build
WORKDIR /src
COPY src/go.mod src/go.sum ./
RUN go mod download
COPY src/ ./
RUN go vet ./... && go test ./... && CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/osaio-bridge .

FROM alpine:3.22
RUN apk add --no-cache ffmpeg ca-certificates tzdata
COPY --from=build /out/osaio-bridge /usr/local/bin/osaio-bridge
ENTRYPOINT ["/usr/local/bin/osaio-bridge"]
