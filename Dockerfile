FROM python:3.13-slim
WORKDIR /app
COPY server.py store.py stats.py settings.py reminder.py trends.py topics.py timeline.py status.py achievements.py collect.py monzo.py chats.py discord_history.py discord_import.py whatsapp.py instagram.py standins.py contacts.py ask.py summarise.py ./
COPY static ./static
ENV ABOLETH_DIARY=/diary ABOLETH_KEYS=/keys ABOLETH_LINK=/link ABOLETH_CHATS=/chats ABOLETH_DOOR=/door PYTHONUNBUFFERED=1
EXPOSE 8721
CMD ["python", "server.py"]
