import os
from google.cloud import storage

PROJECT_ID = os.environ["GCP_PROJECT_ID"]
BUCKET_NAME = f"{PROJECT_ID}-kb"
SOURCE_FILE = "../reference/KB_Services_and_Prices.md"
DESTINATION_BLOB = "KB_Services_and_Prices.txt"

def upload_blob():
    storage_client = storage.Client(project=PROJECT_ID)
    bucket = storage_client.bucket(BUCKET_NAME)
    blob = bucket.blob(DESTINATION_BLOB)

    print(f"Uploading {SOURCE_FILE} to {BUCKET_NAME}/{DESTINATION_BLOB}...")
    blob.upload_from_filename(SOURCE_FILE, content_type="text/plain")
    print("Upload complete.")

if __name__ == "__main__":
    upload_blob()
