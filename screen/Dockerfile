FROM alpine:3.22
RUN apk add --no-cache python3 py3-pillow py3-websocket-client font-dejavu font-nunito tzdata
COPY screen.py trofeo.py calendar_view.py /app/
CMD ["python3", "-u", "/app/screen.py"]
