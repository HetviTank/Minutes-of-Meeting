import boto3
import time
import requests
from fastapi import FastAPI, File, UploadFile, HTTPException
from botocore.exceptions import NoCredentialsError, PartialCredentialsError
import os
from fastapi.responses import JSONResponse
from fpdf import FPDF
import re
from fastapi.middleware.cors import CORSMiddleware

from config import AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY

app = FastAPI()

origins = ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_boto_client(service_name):
    return boto3.client(
        service_name,
        aws_access_key_id=AWS_ACCESS_KEY_ID,
        aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
        region_name=os.getenv('AWS_REGION', 'us-west-2')
    )

s3 = get_boto_client('s3')
transcribe_client = get_boto_client('transcribe')
comprehend = get_boto_client('comprehend')

BUCKET_NAME = "mom-aeonx"

def transcribe_audio(job_name, file_uri):
    transcribe_client.start_transcription_job(
        TranscriptionJobName=job_name,
        Media={'MediaFileUri': file_uri},
        MediaFormat=file_uri.split('.')[-1],
        LanguageCode='en-US'
    )

    while True:
        result = transcribe_client.get_transcription_job(TranscriptionJobName=job_name)
        status = result['TranscriptionJob']['TranscriptionJobStatus']
        if status in ['COMPLETED', 'FAILED']:
            break
        print("Transcription in progress...")
        time.sleep(10)

    if status == 'COMPLETED':
        return result['TranscriptionJob']['Transcript']['TranscriptFileUri']
    else:
        raise HTTPException(status_code=500, detail="Transcription failed.")

def extract_key_phrases(text):
    try:
        response = comprehend.detect_key_phrases(
            Text=text,
            LanguageCode='en'
        )
        key_phrases = [phrase['Text'] for phrase in response['KeyPhrases']]
        return key_phrases
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def extract_important_sentences(text, key_phrases):
    sentences = re.split(r'(?<!\w\.\w.)(?<![A-Z][a-z]\.)(?<=\.|\?)\s', text)
    important_sentences = [
        sentence for sentence in sentences 
        if any(phrase in sentence for phrase in key_phrases)
    ]
    return important_sentences

def save_to_file(sentences, file_name):
    if file_name.endswith('.pdf'):
        pdf = FPDF()
        pdf.add_page()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.set_font("Arial", size=12)

        if not sentences:
            raise HTTPException(status_code=400, detail="No important sentences to save.")

        for sentence in sentences:
            if sentence.strip(): 
                pdf.multi_cell(0, 10, f"-> {sentence}")

        pdf.output(file_name)
    else:
        raise HTTPException(status_code=400, detail="Invalid file extension. Only .pdf is allowed.")
@app.post("/upload/")
async def upload_file(file: UploadFile = File(...)):
    try:
        
        file_location = f"uploads/{file.filename}"
        s3.upload_fileobj(file.file, BUCKET_NAME, file_location)
        file_url = f"https://{BUCKET_NAME}.s3.{s3.meta.region_name}.amazonaws.com/{file_location}"

        job_name = f"transcription-{int(time.time())}"
        transcription_url = transcribe_audio(job_name, file_url)

        response = requests.get(transcription_url)
        print("Transcription URL:", response)
        if response.status_code == 200:
            transcription_text = response.text
            data = response.json()
            transcription_text = data['results']['transcripts'][0]['transcript']

        else:
            raise HTTPException(status_code=500, detail="Failed to download transcription.")

        key_phrases = extract_key_phrases(transcription_text)

        important_sentences = extract_important_sentences(transcription_text, key_phrases)
        file_name = f"important_sentences_{int(time.time())}.pdf"
        save_to_file(important_sentences, file_name)

        s3_path = f"important_sentences/{file_name}"
        s3.upload_file(file_name, BUCKET_NAME, s3_path)

        expiration = 3600 
        presigned_url = s3.generate_presigned_url(
            'get_object',
            Params={'Bucket': BUCKET_NAME, 'Key': s3_path},
            ExpiresIn=expiration
        )

        os.remove(file_name)

        s3.delete_object(Bucket=BUCKET_NAME, Key=file_location)

        return JSONResponse(content={"presigned_url": presigned_url, "file_name": file_name})

    except NoCredentialsError:
        raise HTTPException(status_code=403, detail="AWS credentials not found.")
    
    except PartialCredentialsError:
        raise HTTPException(status_code=403, detail="Incomplete AWS credentials.")
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
