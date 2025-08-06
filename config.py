import json
import os

from fastapi import HTTPException, status


AWS_SECRET_ACCESS_KEY=os.environ.get("aws_secret_access_key")
AWS_ACCESS_KEY_ID=os.environ.get("aws_access_key_id")