import os

# The backend's Cloud Run address, e.g. https://your-service.run.app
SERVICE_URL = os.environ["SERVICE_URL"].rstrip("/")


def print_twilio_steps():
    """
    Print how to connect a Twilio number to the backend.

    Calls must go through the backend, not straight to Dialogflow: the backend
    checks Twilio's signature and saves the call for the dashboard.
    """
    print("To connect your Twilio number:")
    print("1. Open https://console.twilio.com and go to Phone Numbers > Manage > Active Numbers")
    print("2. Choose the number")
    print("3. Under 'A call comes in', select 'Webhook' and 'HTTP POST'")
    print("4. Paste this address, then save:")
    print(f"\n{SERVICE_URL}/api/twilio/voice\n")


if __name__ == "__main__":
    print_twilio_steps()
