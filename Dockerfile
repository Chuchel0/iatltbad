# 1. Use an official Python runtime as a parent image
FROM python:3.11-slim

# 2. Set the working directory
WORKDIR /app

# 3. Set environment variables
ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

# 4. Install system dependencies
RUN apt-get update && apt-get install -y sqlite3 && rm -rf /var/lib/apt/lists/*

# 5. Copy the requirements file and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# 6. Copy the application code into a nested 'app' directory
# This creates the /app/app structure that Python expects for a package
COPY ./app /app/app

# 7. Expose the port the app runs on
EXPOSE 8000

# 8. Define the default command using the correct module path
# This tells uvicorn to look for the 'main' module inside the 'app' package
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]