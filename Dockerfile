FROM python:3.12-slim

WORKDIR /app

# Install dependencies first (cached layer)
COPY pyproject.toml README.md LICENSE ./
COPY src/ src/
RUN pip install --no-cache-dir -e .

# Copy examples
COPY examples/ examples/

# Default: inspect the example server
ENTRYPOINT ["realmtrix"]
CMD ["inspect", "--stdio", "python3 /app/examples/example_mcp_server.py"]
