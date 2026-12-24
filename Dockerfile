FROM python:3.12-slim-trixie
RUN pip install --no-cache-dir uv==0.14.0 && useradd --create-home bot && mkdir /app && chown bot /app
USER bot
WORKDIR /app
ENV UV_LINK_MODE=copy
COPY --chown=bot pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src/bot/tika_install.py /tmp/
RUN .venv/bin/python /tmp/tika_install.py
COPY --chown=bot README.md ./
COPY --chown=bot src src
COPY --chown=bot db db
COPY --chown=bot examples examples
RUN uv sync --locked --no-dev
ENV PATH=/app/.venv/bin:$PATH
EXPOSE 8000
# Kabın içi dışarıya kapalıdır; adresi kimin göreceğini compose.yml'deki ports satırı belirler.
CMD ["python", "-m", "bot.web", "--host", "0.0.0.0"]
