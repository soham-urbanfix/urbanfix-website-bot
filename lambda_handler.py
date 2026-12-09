"""AWS Lambda entry point.

Mangum adapts the existing FastAPI app to the Lambda runtime, so the same code
runs locally with uvicorn and on AWS Lambda behind a Function URL.
"""

from mangum import Mangum

from api.app import app

# lifespan="off": Lambda has no long-running startup/shutdown; the app's
# lifespan only logs/validates, which is not required per invocation.
handler = Mangum(app, lifespan="off")
