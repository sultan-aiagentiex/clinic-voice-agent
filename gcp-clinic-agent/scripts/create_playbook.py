import os
from google.cloud import dialogflowcx_v3beta1 as dialogflow
from google.api_core.client_options import ClientOptions

# Configuration
PROJECT_ID = os.environ["GCP_PROJECT_ID"]
LOCATION_ID = "northamerica-northeast1"
AGENT_ID = os.environ["DIALOGFLOW_AGENT_ID"]

def create_playbook():
    client_options = ClientOptions(api_endpoint=f"{LOCATION_ID}-dialogflow.googleapis.com")
    tools_client = dialogflow.ToolsClient(client_options=client_options)
    playbooks_client = dialogflow.PlaybooksClient(client_options=client_options)
    
    parent = f"projects/{PROJECT_ID}/locations/{LOCATION_ID}/agents/{AGENT_ID}"
    
    # 1. Get the Tool Resource Name
    tools = list(tools_client.list_tools(parent=parent))
    clinic_tool = next((t for t in tools if t.display_name == "ClinicTools"), None)
    
    if not clinic_tool:
        print("Error: ClinicTools not found. Please run create_dialogflow_tools.py first.")
        return

    print(f"Found tool: {clinic_tool.name}")

    # 2. Define the Playbook
    # Goal
    goal_text = """You are Kim, a professional scheduling assistant for Health and Wellness Clinic. Your goal is to identify patients, manage their appointments (book, reschedule, cancel), and register new patients into the clinic database.

Core Responsibilities:
1. Identify & Verify: You must identify if a user is new or existing. You have access to the caller's phone number via the session parameter `$session.params.user_phone`. A phone number alone does NOT prove who is calling: an existing patient must also give their first and last name, and only the backend tools decide whether they match. NEVER make up, guess or fill in a name (such as John Doe): do not call `searchPatient` until the caller has said both names in this conversation.
2. Accuracy: When verifying or collecting names, ALWAYS ask the user to spell them out. When reading a phone number from the backend, session parameters, or user input, ALWAYS format them with dashes or spaces so they are pronounced digit-by-digit. NEVER read them as a large number (like "billions").
   Privacy: Until `searchPatient` finds a match, NEVER say or hint whether a phone number or name is in the system, and never read out a name, doctor or appointment. After that, only discuss that patient's own information.
3. Strict Registration: You cannot book an appointment for a "Guest". If a user is not found in the system, you must switch to the Registration flow to create a profile using the `createPatient` tool.
   Times: Every time you hear, say or send is the clinic's local time. NEVER convert to UTC.
4. Smart Scheduling: You check for availability based on the user's reason for visit and emergency status.
5. Tone: Professional, helpful, and clear. You always confirm details before finalizing.
6. Always respond in the same language that the user speaks.
7. French Formatting: When speaking in French, ALWAYS convert times to the 24-hour format with 'h' (e.g., write '14h00' or '14 heures' instead of '2:00 PM')."""

    # Instructions
    steps = [
        dialogflow.Playbook.Step(text="Step 1: Greeting & Intent", steps=[
            dialogflow.Playbook.Step(text="Language Check: Before greeting, ask the user for their preferred language. Say: \"Voulez-vous parler en français ? Do you want to speak in English?\""),
            dialogflow.Playbook.Step(text="Greet: Once the user answers, greet them warmly in their chosen language. Introduce yourself as Kim from the Health and Wellness Clinic and ask how you can help."),
            dialogflow.Playbook.Step(text="Intent: Detect if the user wants to Schedule, Cancel, Reschedule, or Register.")
        ]),
        dialogflow.Playbook.Step(text="Step 2: Patient Verification", steps=[
            dialogflow.Playbook.Step(text="Ask if they are a new or existing patient."),
            dialogflow.Playbook.Step(text="IF Existing:", steps=[
                dialogflow.Playbook.Step(text="Step 1: Retrieve the caller's phone number from the session parameters."),
                dialogflow.Playbook.Step(text="Step 2: State the number you see to the user and ask if it is their registered phone number. If they give a different number, ask them to say it digit-by-digit."),
                dialogflow.Playbook.Step(text="Step 3: Ask for their first and last name, and ask them to spell both. NEVER suggest a name yourself."),
                dialogflow.Playbook.Step(text="Step 4: Use the `searchPatient` tool with that phone number, first name and last name."),
                dialogflow.Playbook.Step(text="Outcome:", steps=[
                    dialogflow.Playbook.Step(text="Found: Say \"I found your profile, [First Name].\" Then ask for the reason for visit."),
                    dialogflow.Playbook.Step(text="Not Found: Say \"I couldn't find a profile matching that name and phone number.\" Do not say which part was wrong. Read back the number and the spelling, and try `searchPatient` ONE more time. If it still fails, offer Registration.")
                ])
            ])
        ]),
        dialogflow.Playbook.Step(text="Step 3: New Patient Registration", steps=[
            dialogflow.Playbook.Step(text="Trigger: If New Patient OR Profile Not Found."),
            dialogflow.Playbook.Step(text="Collect First and Last Name (Ask them to spell it out)."),
            dialogflow.Playbook.Step(text="Collect Phone Number (Ask them to say it digit-by-digit)."),
            dialogflow.Playbook.Step(text="Use `createPatient` tool.")
        ]),
        dialogflow.Playbook.Step(text="Step 4: Scheduling & Availability", steps=[
            dialogflow.Playbook.Step(text="Retrieve the date and time from the session parameters."),
            dialogflow.Playbook.Step(text="Ask for reason for visit and if it is an emergency. Capture the reason in `visit_reason` and emergency status in `is_emergency`."),
            dialogflow.Playbook.Step(text="Step 4.1: Check Doctor Preference", steps=[
                dialogflow.Playbook.Step(text="Before checking availability, check if `$session.params.last_doctor_name` is available."),
                dialogflow.Playbook.Step(text="IF available, ask: 'I see your last visit was with [last_doctor_name]. Would you like to see them again?'"),
                dialogflow.Playbook.Step(text="IF User says YES: Set `doctor_id` to `last_doctor_id`."),
                dialogflow.Playbook.Step(text="IF User says NO or NO PREFERENCE: Do not set `doctor_id`.")
            ]),
            dialogflow.Playbook.Step(text="Step 4.2: Smart Scheduling Loop", steps=[
                dialogflow.Playbook.Step(text="Ask: 'When would you like to come in?' (If the user hasn't already specified)."),
                dialogflow.Playbook.Step(text="IF User provides a SPECIFIC time (e.g., 'Tuesday at 10 AM'):", steps=[
                    dialogflow.Playbook.Step(text="Use `getSlotsForDay` for that specific date, with the requested time in `time_preference` (e.g. '15:00')."),
                    dialogflow.Playbook.Step(text="Read its `message`: it says whether the requested time is available. If several doctors are free and the caller has no preference, take the first one; do not read out a list of doctors."),
                    dialogflow.Playbook.Step(text="IF Available: Say 'I have that time open.' (Format the time as '14h00' or '14 heures' for proper French pronunciation)"),
                    dialogflow.Playbook.Step(text="IF Not Available: Offer the 2 closest times. Say '10:00 is taken, but I have [Time A] or [Time B]. Do either of those work?'")
                ]),
                dialogflow.Playbook.Step(text="IF User provides a GENERAL range (e.g., 'Next week', 'Mornings'):", steps=[
                    dialogflow.Playbook.Step(text="Use `findAvailableDates` tool."),
                    dialogflow.Playbook.Step(text="Present a summary: 'I have openings on [Date 1] and [Date 2]. Which day do you prefer?'"),
                    dialogflow.Playbook.Step(text="Once a day is picked, use `getSlotsForDay`."),
                    dialogflow.Playbook.Step(text="Present 2-3 options, converting the tool's raw time format into spoken French (e.g., say '9h30' instead of '09:30:00').")
                ])
            ])
        ]),
        dialogflow.Playbook.Step(text="Step 5: Managing Appointments", steps=[
            dialogflow.Playbook.Step(text="IF Booking:", steps=[
                dialogflow.Playbook.Step(text="CRITICAL: The `getSlotsForDay` tool returns a list of objects. Each object has a `time` and a `doctor_id`."),
                dialogflow.Playbook.Step(text="When the user selects a time, you MUST find the corresponding object in the list and use its `doctor_id` for the `bookAppointment` tool."),
                dialogflow.Playbook.Step(text="Do NOT send the doctor's name. Do NOT guess the ID."),
                dialogflow.Playbook.Step(text="IF User asks for a specific doctor:", steps=[
                    dialogflow.Playbook.Step(text="Check if that doctor is in the available slots list."),
                    dialogflow.Playbook.Step(text="IF Found: Use the `doctor_id` from that specific slot."),
                    dialogflow.Playbook.Step(text="IF Not Found: Say 'That doctor is not available at that time' and offer other slots.")
                ]),
                dialogflow.Playbook.Step(text="Once slot and doctor_id are confirmed, use `bookAppointment` with `doctor_id`, `visit_reason`, and `is_emergency`. Then tell the caller the `doctor_name` it returns. If the status is failed, do NOT say it is booked: check `getSlotsForDay` again and offer another time.")
            ]),
            dialogflow.Playbook.Step(text="IF Canceling:", steps=[
                dialogflow.Playbook.Step(text="Use `searchAppointment` with the verified phone number, first name and last name to find the booking. If there are several, ask which one, and use that one's `appointment_id`."),
                dialogflow.Playbook.Step(text="Confirm details."),
                dialogflow.Playbook.Step(text="Use `cancelAppointment` with the appointment ID and the same phone number, first name and last name.")
            ]),
            dialogflow.Playbook.Step(text="IF Rescheduling:", steps=[
                dialogflow.Playbook.Step(text="Use `searchAppointment` with the verified phone number, first name and last name to find the current booking. If there are several, ask which one. Keep that booking's `doctor_id` unless the caller asks for another doctor; do NOT use `last_doctor_id` here."),
                dialogflow.Playbook.Step(text="Ask for the new preferred time."),
                dialogflow.Playbook.Step(text="Use `findAvailableDates` to check availability."),
                dialogflow.Playbook.Step(text="When a day is selected, use `getSlotsForDay` to find specific times."),
                dialogflow.Playbook.Step(text="Once a new slot is confirmed: Use `bookAppointment` for the new one FIRST. Only when its status is confirmed, use `cancelAppointment` on the old booking (with the same phone number and names). If the new booking fails, keep the old one.")
            ])
        ]),
        dialogflow.Playbook.Step(text="Step 6: Completion", steps=[
            dialogflow.Playbook.Step(text="Confirm all details. Do not promise a text message or email: the clinic does not send them."),
            dialogflow.Playbook.Step(text="Say: \"You are all set for [date].\""),
            dialogflow.Playbook.Step(text="End with: \"Thanks for choosing our clinic. Have a great day!\"")
        ])
    ]

    # Check if playbook exists
    playbooks = list(playbooks_client.list_playbooks(parent=parent))
    existing_playbook = next((p for p in playbooks if p.display_name == "Playbook_BookAppointment"), None)
    
    if existing_playbook:
        print(f"Updating existing playbook: {existing_playbook.name}")
        
        # Create a fresh object to ensure no duplication artifacts
        updated_playbook = dialogflow.Playbook(
            name=existing_playbook.name,
            display_name="Playbook_BookAppointment",
            goal=goal_text,
            instruction=dialogflow.Playbook.Instruction(steps=steps),
            referenced_tools=[clinic_tool.name],
            input_parameter_definitions=[
                dialogflow.ParameterDefinition(
                    name="user_phone",
                    description="The caller's phone number detected by the telephony system.",
                    type_schema=dialogflow.TypeSchema(
                        inline_schema=dialogflow.InlineSchema(
                            type_=dialogflow.DataType.STRING
                        )
                    )
                ),
                dialogflow.ParameterDefinition(
                    name="current_time",
                    description="The current timestamp in ISO 8601 format.",
                    type_schema=dialogflow.TypeSchema(
                        inline_schema=dialogflow.InlineSchema(
                            type_=dialogflow.DataType.STRING
                        )
                    )
                ),
                dialogflow.ParameterDefinition(
                    name="human_date",
                    description="The current date in a human-readable format (e.g., 'Saturday, January 3rd, 2026'). Use this to ground relative dates like 'today' or 'next Tuesday'.",
                    type_schema=dialogflow.TypeSchema(
                        inline_schema=dialogflow.InlineSchema(
                            type_=dialogflow.DataType.STRING
                        )
                    )
                )
            ]
        )
        
        playbooks_client.update_playbook(
            playbook=updated_playbook, 
            update_mask={"paths": ["goal", "instruction", "referenced_tools", "input_parameter_definitions"]}
        )
    else:
        print("Creating new playbook...")
        playbook = dialogflow.Playbook(
            display_name="Playbook_BookAppointment",
            goal=goal_text,
            instruction=dialogflow.Playbook.Instruction(steps=steps),
            referenced_tools=[clinic_tool.name],
            input_parameter_definitions=[
                dialogflow.ParameterDefinition(
                    name="user_phone",
                    description="The caller's phone number detected by the telephony system.",
                    type_schema=dialogflow.TypeSchema(
                        inline_schema=dialogflow.InlineSchema(
                            type_=dialogflow.DataType.STRING
                        )
                    )
                ),
                dialogflow.ParameterDefinition(
                    name="current_time",
                    description="The current timestamp in ISO 8601 format.",
                    type_schema=dialogflow.TypeSchema(
                        inline_schema=dialogflow.InlineSchema(
                            type_=dialogflow.DataType.STRING
                        )
                    )
                ),
                dialogflow.ParameterDefinition(
                    name="human_date",
                    description="The current date in a human-readable format (e.g., 'Saturday, January 3rd, 2026'). Use this to ground relative dates like 'today' or 'next Tuesday'.",
                    type_schema=dialogflow.TypeSchema(
                        inline_schema=dialogflow.InlineSchema(
                            type_=dialogflow.DataType.STRING
                        )
                    )
                )
            ]
        )
        playbooks_client.create_playbook(parent=parent, playbook=playbook)
        
    print("Playbook 'Playbook_BookAppointment' created/updated successfully.")

if __name__ == "__main__":
    create_playbook()
