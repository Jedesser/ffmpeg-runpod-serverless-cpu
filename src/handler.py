import os
import runpod
import subprocess
import shlex
import asyncio
import aiohttp
import shutil
import boto3
import base64
from urllib.parse import urlparse

# S3-клиент для Beget (откат boto3 в requirements: boto3==1.35.99)
from botocore.config import Config
s3 = boto3.client(
    's3',
    aws_access_key_id=os.environ['AWS_ACCESS_KEY_ID'],
    aws_secret_access_key=os.environ['AWS_SECRET_ACCESS_KEY'],
    endpoint_url='https://s3.ru1.storage.beget.cloud',
    region_name='ru-central-1',
    config=Config(signature_version='s3v4', parameter_validation=False)
)

def parse_s3_uri(uri):
    path = uri[5:]
    bucket, key = path.split('/', 1)
    return bucket, key, os.path.basename(key)

async def download_file(url: str, dest_path: str):
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Failed to download {url}: HTTP {resp.status}")
            with open(dest_path, "wb") as f:
                while True:
                    chunk = await resp.content.read(64*1024)
                    if not chunk:
                        break
                    f.write(chunk)

async def upload_file(local_path, upload_url):
    if upload_url.startswith('s3://'):
        bucket, key, _ = parse_s3_uri(upload_url)
        try:
            with open(local_path, 'rb') as f:
                s3.upload_fileobj(
                    f,
                    bucket,
                    key,
                    ExtraArgs={'ContentType': 'video/mp4'}
                )
            print(f"✅ Successfully uploaded to s3://{bucket}/{key}")
            return True
        except Exception as e:
            print(f"❌ S3 upload error: {e}")
            return False
    else:
        async with aiohttp.ClientSession() as session:
            with open(local_path, 'rb') as f:
                resp = await session.put(upload_url, data=f)
                return resp.status == 200

def run_ffmpeg(cmd):
    print(f"📝 Running CPU FFmpeg command: {cmd[:200]}...")
    args = shlex.split(cmd)
    proc = subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=600  # до 10 минут
    )
    if proc.returncode != 0:
        print(f"❌ FFmpeg error: {proc.stderr}")
    return {
        'success': proc.returncode == 0,
        'stdout': proc.stdout,
        'stderr': proc.stderr,
        'returncode': proc.returncode
    }

async def notify_callback(callback_url, payload):
    if not callback_url:
        return
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(callback_url, json=payload, timeout=15) as resp:
                print(f"📞 Callback sent to {callback_url}, status: {resp.status}")
    except Exception as e:
        print(f"❌ Callback failed: {e}")

async def process_job(job):
    input_urls = job.get('input_urls', [])
    raw_cmd = job.get('ffmpeg_command', '')
    upload_url = job.get('upload_url', '')
    callback_url = job.get('callback_url', '')
    task_id = job.get('task_id', 'task')

    try:
        try:
            decoded = base64.b64decode(raw_cmd).decode('utf-8')
            cmd_template = decoded
            print("✅ Decoded base64 command")
        except Exception:
            cmd_template = raw_cmd
            print("📝 Using raw command")

        work_dir = os.path.join('/tmp', task_id)
        os.makedirs(work_dir, exist_ok=True)

        local_paths = []
        for idx, url in enumerate(input_urls):
            ext = os.path.splitext(urlparse(url).path)[1] or '.mp4'
            local_file = os.path.join(work_dir, f"input_{idx}{ext}")
            print(f"⬇️ Downloading input_{idx}")
            await download_file(url, local_file)
            if not os.path.exists(local_file):
                raise RuntimeError(f"Failed to download {url}")
            local_paths.append(local_file)

        cmd = cmd_template
        for idx, path in enumerate(local_paths):
            cmd = cmd.replace(f"{{input_{idx}}}", path)
        output_path = os.path.join(work_dir, "output.mp4")
        cmd = cmd.replace("{output}", output_path)

        print(f"📏 Final command length: {len(cmd)}")
        result = run_ffmpeg(cmd)
        if not result['success']:
            raise RuntimeError(f"FFmpeg failed: {result['stderr']}")

        if not os.path.exists(output_path):
            raise RuntimeError("Output file not created")

        size = os.path.getsize(output_path)
        print(f"🎬 Output created: {size} bytes")

        if upload_url:
            print(f"⬆️ Uploading to {upload_url}")
            if not await upload_file(output_path, upload_url):
                raise RuntimeError("Upload failed")
            output_ref = upload_url
        else:
            output_ref = output_path

        if callback_url:
            await notify_callback(callback_url, {
                'task_id': task_id,
                'status': 'completed',
                'output_url': output_ref,
                'file_size': size
            })

        return {'success': True, 'output_url': output_ref, 'file_size': size}

    except Exception as e:
        print(f"💥 Job failed: {e}")
        if callback_url:
            asyncio.create_task(notify_callback(callback_url, {
                'task_id': task_id,
                'status': 'error',
                'error_message': str(e)
            }))
        return {'error': str(e)}

    finally:
        try:
            shutil.rmtree(work_dir, ignore_errors=True)
            print(f"🧹 Cleaned up: {work_dir}")
        except Exception as e:
            print(f"⚠️ Cleanup failed: {e}")

async def handler(event):
    job_input = event.get('input', {})
    print(f"🚀 Processing job: {job_input.get('task_id', 'unknown')}")
    return await process_job(job_input)

if __name__ == "__main__":
    print("🎬 Starting FFmpeg CPU-only Handler v1.0")
    runpod.serverless.start({"handler": handler})
