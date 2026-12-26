@echo off
echo ========================================================
echo Deploying Clinic Agent Backend to Google Cloud Run...
echo ========================================================

REM Configuration
if "%GCP_PROJECT_ID%"=="" (
  echo Set GCP_PROJECT_ID to your Google Cloud project first.
  exit /b 1
)
set IMAGE_TAG=northamerica-northeast1-docker.pkg.dev/%GCP_PROJECT_ID%/clinic-repo/clinic-agent:latest
set SERVICE_NAME=clinic-agent
set REGION=northamerica-northeast1
set BUILD_CONTEXT=gcp-clinic-agent

REM 1. Build the container image
echo Building container image...
echo Command: gcloud.cmd builds submit --tag %IMAGE_TAG% %BUILD_CONTEXT%
call gcloud.cmd builds submit --tag %IMAGE_TAG% %BUILD_CONTEXT%
if errorlevel 1 (
  echo Build failed. Nothing was deployed.
  exit /b 1
)

REM 2. Deploy to Cloud Run
echo.
echo Deploying to Cloud Run...
echo Command: gcloud.cmd run deploy %SERVICE_NAME% --image %IMAGE_TAG% --region %REGION% --platform managed --allow-unauthenticated --timeout 3600 --env-vars-file %BUILD_CONTEXT%\env.yaml
call gcloud.cmd run deploy %SERVICE_NAME% ^
  --image %IMAGE_TAG% ^
  --region %REGION% ^
  --platform managed ^
  --allow-unauthenticated ^
  --timeout 3600 ^
  --env-vars-file %BUILD_CONTEXT%\env.yaml
if errorlevel 1 (
  echo Deployment failed.
  exit /b 1
)

echo.
echo ========================================================
echo Deployment Complete!
echo.
echo Your Backend URL is shown above (look for 'Service URL').
echo Copy that URL and append '/api/twilio/voice' for Twilio.
echo Example: https://clinic-agent-xyz.a.run.app/api/twilio/voice
echo ========================================================
pause
