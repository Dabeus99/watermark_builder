import json, base64, boto3, os, uuid, io
from PIL import Image, ImageDraw, ImageFont

s3 = boto3.client('s3')
dynamodb = boto3.resource('dynamodb', region_name='us-east-1')
sns = boto3.client('sns')

BUCKET_NAME = os.environ['BUCKET_NAME']
TOPIC_ARN = os.environ['TOPIC_ARN']
TABLE_NAME = 'WatermarkLogs'

def lambda_handler(event, context):
    try:
        body = json.loads(event.get('body', '{}'))
        original_file_name = body.get('fileName', 'unknown.jpg')
        watermark_text = body.get('watermarkText', 'None')
        base64_image = body.get('image', '')

        # Match the exact keys the frontend sends
        user_font_size = int(body.get('fontSize', 150))
        user_pos_x     = int(body.get('posX', 100))   # was 'positionX' — fixed
        user_pos_y     = int(body.get('posY', 100))   # was 'positionY' — fixed

        if not base64_image:
            raise ValueError("No image data provided.")

        if "base64," in base64_image:
            base64_image = base64_image.split("base64,")[1]

        unique_id = str(uuid.uuid4())[:8]
        file_name = f"{unique_id}_{original_file_name}"
        image_data = base64.b64decode(base64_image)

        # --- WATERMARK ---
        image = Image.open(io.BytesIO(image_data))
        draw = ImageDraw.Draw(image)

        try:
            custom_font = ImageFont.load_default(size=user_font_size)
        except TypeError:
            custom_font = ImageFont.load_default()

        draw.text((user_pos_x, user_pos_y), watermark_text, fill="red", font=custom_font)

        buffer = io.BytesIO()
        img_format = image.format if image.format else 'JPEG'
        image.save(buffer, format=img_format)
        watermarked_bytes = buffer.getvalue()
        # -----------------

        s3.put_object(Bucket=BUCKET_NAME, Key=file_name, Body=watermarked_bytes)

        table = dynamodb.Table(TABLE_NAME)
        table.put_item(
            Item={
                'fileName': file_name,
                'watermarkText': watermark_text,
                'fontSize': user_font_size,
                'posX': user_pos_x,
                'posY': user_pos_y,
                'status': 'Processed'
            }
        )

        presigned_url = s3.generate_presigned_url(
            'get_object',
            Params={
                'Bucket': BUCKET_NAME,
                'Key': file_name,
                'ResponseContentDisposition': f'attachment; filename="watermarked_{original_file_name}"'
            },
            ExpiresIn=86400
        )

        sns.publish(
            TopicArn=TOPIC_ARN,
            Subject="Your Watermarked Image is Ready!",
            Message=(
                f"Success! Your image has been processed.\n\n"
                f"Watermark text: '{watermark_text}'\n"
                f"Font size: {user_font_size} | Position: ({user_pos_x}, {user_pos_y})\n\n"
                f"Download link (expires in 24 hours):\n{presigned_url}"
            )
        )

        return {
            'statusCode': 200,
            'body': json.dumps({
                'message': 'Success',
                'savedFileName': file_name,
                'imageUrl': presigned_url
            })
        }

    except Exception as e:
        print(f"CRITICAL ERROR: {str(e)}")
        return {
            'statusCode': 500,
            'body': json.dumps({'error': str(e)})
        }