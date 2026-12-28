# An exact version and digest, so that the same code always gives the same image.
FROM docker.io/library/python:3.14-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193

# The server runs the app as this number. Put the same one in the app file, as "user".
RUN adduser --disabled-password --uid 1000 app \
    && mkdir /data && chown app:app /data

# Before COPY, which would make the folder with the rights of the file, and closed to the app.
WORKDIR /app

# --chmod, because files that only you can read on your computer stay that way in the image.
COPY --chmod=0555 start /usr/local/bin/start
COPY --chmod=0444 app.py .

USER 1000
EXPOSE 8080
ENTRYPOINT ["start"]
CMD ["python3", "app.py"]
