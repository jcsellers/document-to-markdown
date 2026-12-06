FROM apify/actor-python:3.12

# Tesseract reads scanned pages and images; the language packs listed are the ones ocrLanguages offers.
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-osd tesseract-ocr-eng tesseract-ocr-deu \
       tesseract-ocr-fra tesseract-ocr-spa tesseract-ocr-ita tesseract-ocr-por tesseract-ocr-nld \
       tesseract-ocr-pol tesseract-ocr-rus tesseract-ocr-tur tesseract-ocr-jpn tesseract-ocr-chi-sim \
       tesseract-ocr-chi-tra tesseract-ocr-kor tesseract-ocr-ara tesseract-ocr-hin tesseract-ocr-vie \
    && rm -rf /var/lib/apt/lists/*
USER myuser

COPY --chown=myuser:myuser pyproject.toml uv.lock README.md ./
COPY --chown=myuser:myuser src ./src
RUN pip install --no-cache-dir . && python -c "import doc_to_markdown.main" && tesseract --list-langs

CMD ["python", "-m", "doc_to_markdown"]
