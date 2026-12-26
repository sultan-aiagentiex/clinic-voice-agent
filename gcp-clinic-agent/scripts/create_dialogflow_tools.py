import os
from google.cloud import dialogflowcx_v3beta1 as dialogflow
from google.api_core.client_options import ClientOptions
import json

# Configuration
PROJECT_ID = os.environ["GCP_PROJECT_ID"]
LOCATION_ID = "northamerica-northeast1"
AGENT_ID = os.environ["DIALOGFLOW_AGENT_ID"]

def create_tools():
    # The backend's Cloud Run URL, e.g. https://your-service.run.app
    service_url = os.environ.get("SERVICE_URL", "").rstrip("/")
    if not service_url.startswith("https://"):
        raise SystemExit("Set SERVICE_URL to the backend's https:// address first.")

    client_options = ClientOptions(api_endpoint=f"{LOCATION_ID}-dialogflow.googleapis.com")
    tools_client = dialogflow.ToolsClient(client_options=client_options)
    
    parent = f"projects/{PROJECT_ID}/locations/{LOCATION_ID}/agents/{AGENT_ID}"
    
    # Define the OpenAPI Schema
    openapi_schema = {
      "openapi": "3.1.0",
      "info": {
        "title": "Clinic Voice Agent Tools",
        "description": "Tools for the Clinic Voice Agent to manage appointments and patients.",
        "version": "1.0.0"
      },
      "servers": [
        {
          "url": service_url
        }
      ],
      "paths": {
        "/api/tools/find-available-dates": {
          "post": {
            "operationId": "findAvailableDates",
            "summary": "Find Available Dates",
            "description": "Scans for days with availability matching broad criteria.",
            "requestBody": {
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/FindAvailableDatesRequest"
                  }
                }
              },
              "required": True
            },
            "responses": {
              "200": {
                "description": "Successful Response",
                "content": {
                  "application/json": {
                    "schema": {
                      "$ref": "#/components/schemas/FindAvailableDatesResponse"
                    }
                  }
                }
              }
            }
          }
        },
        "/api/tools/get-slots-for-day": {
          "post": {
            "operationId": "getSlotsForDay",
            "summary": "Get Slots For Day",
            "description": "Gets specific slots for a chosen day.",
            "requestBody": {
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/GetSlotsForDayRequest"
                  }
                }
              },
              "required": True
            },
            "responses": {
              "200": {
                "description": "Successful Response",
                "content": {
                  "application/json": {
                    "schema": {
                      "$ref": "#/components/schemas/GetSlotsForDayResponse"
                    }
                  }
                }
              }
            }
          }
        },
        "/api/tools/book-appointment": {
          "post": {
            "operationId": "bookAppointment",
            "summary": "Book Appointment",
            "description": "Books an appointment for a specific patient and doctor at a given time.",
            "requestBody": {
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/BookAppointmentRequest"
                  }
                }
              },
              "required": True
            },
            "responses": {
              "200": {
                "description": "Successful Response",
                "content": {
                  "application/json": {
                    "schema": {
                      "$ref": "#/components/schemas/BookingResponse"
                    }
                  }
                }
              }
            }
          }
        },
        "/api/tools/search-doctor": {
          "post": {
            "operationId": "searchDoctor",
            "summary": "Search Doctor",
            "description": "Searches for a doctor by name to get their UUID.",
            "requestBody": {
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/SearchDoctorRequest"
                  }
                }
              },
              "required": True
            },
            "responses": {
              "200": {
                "description": "Successful Response",
                "content": {
                  "application/json": {
                    "schema": {
                      "$ref": "#/components/schemas/DoctorResponse"
                    }
                  }
                }
              }
            }
          }
        },
        "/api/tools/create-patient": {
          "post": {
            "operationId": "createPatient",
            "summary": "Create Patient",
            "description": "Creates a new patient profile in the system.",
            "requestBody": {
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/CreatePatientRequest"
                  }
                }
              },
              "required": True
            },
            "responses": {
              "200": {
                "description": "Successful Response",
                "content": {
                  "application/json": {
                    "schema": {
                      "$ref": "#/components/schemas/PatientResponse"
                    }
                  }
                }
              }
            }
          }
        },
        "/api/tools/search-patient": {
          "post": {
            "operationId": "searchPatient",
            "summary": "Search Patient",
            "description": "Finds an existing patient by phone number and full name. Both must match.",
            "requestBody": {
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/SearchPatientRequest"
                  }
                }
              },
              "required": True
            },
            "responses": {
              "200": {
                "description": "Successful Response",
                "content": {
                  "application/json": {
                    "schema": {
                      "$ref": "#/components/schemas/PatientResponse"
                    }
                  }
                }
              }
            }
          }
        },
        "/api/tools/search-appointment": {
          "post": {
            "operationId": "searchAppointment",
            "summary": "Search Appointment",
            "description": "Finds upcoming appointments for a patient. Phone number and full name must match.",
            "requestBody": {
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/SearchAppointmentRequest"
                  }
                }
              },
              "required": True
            },
            "responses": {
              "200": {
                "description": "Successful Response",
                "content": {
                  "application/json": {
                    "schema": {
                      "$ref": "#/components/schemas/SearchAppointmentResponse"
                    }
                  }
                }
              }
            }
          }
        },
        "/api/tools/cancel-appointment": {
          "post": {
            "operationId": "cancelAppointment",
            "summary": "Cancel Appointment",
            "description": "Cancels an appointment that belongs to the caller. Phone number and full name must match.",
            "requestBody": {
              "content": {
                "application/json": {
                  "schema": {
                    "$ref": "#/components/schemas/CancelAppointmentRequest"
                  }
                }
              },
              "required": True
            },
            "responses": {
              "200": {
                "description": "Successful Response",
                "content": {
                  "application/json": {
                    "schema": {
                      "$ref": "#/components/schemas/CancelAppointmentResponse"
                    }
                  }
                }
              }
            }
          }
        }
      },
      "components": {
        "schemas": {
          "FindAvailableDatesRequest": {
            "type": "object",
            "properties": {
              "start_date": {
                "type": "string",
                "description": "Start date in YYYY-MM-DD format.",
                "nullable": True
              },
              "date_range": {
                "type": "string",
                "description": "Number of days to scan (default 7).",
                "default": "7"
              },
              "time_preference": {
                "type": "string",
                "description": "Time preference: 'morning', 'afternoon', or 'any'.",
                "default": "any"
              },
              "doctor_id": {
                "type": "string",
                "description": "Optional doctor ID.",
                "nullable": True
              }
            }
          },
          "FindAvailableDatesResponse": {
            "type": "object",
            "properties": {
              "available_dates": {
                "type": "array",
                "items": {
                  "type": "object",
                  "properties": {
                    "date": { "type": "string" },
                    "weekday": { "type": "string" },
                    "status": { "type": "string" }
                  }
                }
              },
              "message": { "type": "string" }
            }
          },
          "GetSlotsForDayRequest": {
            "type": "object",
            "properties": {
              "date": {
                "type": "string",
                "description": "The specific date to check (YYYY-MM-DD)."
              },
              "time_preference": {
                "type": "string",
                "description": "'morning', 'afternoon', 'any', or the specific time the caller asked for in 24-hour format, e.g. '15:00'. With a specific time, only that time or the closest free times are returned.",
                "default": "any"
              },
              "doctor_id": {
                "type": "string",
                "description": "Optional doctor ID.",
                "nullable": True
              }
            },
            "required": ["date"]
          },
          "GetSlotsForDayResponse": {
            "type": "object",
            "properties": {
              "daily_slots": {
                "type": "array",
                "items": {
                  "type": "object",
                  "properties": {
                    "time": { "type": "string" },
                    "doctor_name": { "type": "string" },
                    "doctor_id": { "type": "string", "description": "UUID of the doctor. Copy it exactly into bookAppointment." }
                  }
                }
              },
              "message": { "type": "string" }
            }
          },
          "BookAppointmentRequest": {
            "type": "object",
            "properties": {
              "patient_id": {
                "type": "string",
                "description": "The UUID of the patient. You MUST obtain this from 'createPatient' or 'searchPatient'. Do not infer or guess."
              },
              "phone_number": {
                "type": "string",
                "description": "The patient's phone number (alternative to patient_id).",
                "nullable": True
              },
              "doctor_id": {
                "type": "string",
                "description": "The UUID of the doctor. You MUST use the 'doctor_id' of the slot the caller chose, exactly as 'getSlotsForDay' returned it. Do NOT send a name or invent an ID.",
                "nullable": True
              },
              "appointment_time": {
                "type": "string",
                "description": "The clinic's LOCAL time as a plain string, e.g. '2025-12-30T14:00:00' for 2 PM. NEVER convert to UTC and never add 'Z' or an offset. Do NOT send a JSON object."
              },
              "visit_reason": {
                "type": "string",
                "description": "The reason for the visit (e.g. 'toothache', 'checkup').",
                "nullable": True
              },
              "is_emergency": {
                "type": "boolean",
                "description": "Whether this is an emergency appointment.",
                "default": False
              }
            },
            "required": ["patient_id", "appointment_time", "doctor_id"]
          },
          "SearchDoctorRequest": {
            "type": "object",
            "properties": {
              "doctor_name": {
                "type": "string",
                "description": "The name of the doctor to search for (e.g. 'Smith')."
              }
            },
            "required": ["doctor_name"]
          },
          "CreatePatientRequest": {
            "type": "object",
            "properties": {
              "first_name": {
                "type": "string",
                "description": "Patient's first name."
              },
              "last_name": {
                "type": "string",
                "description": "Patient's last name."
              },
              "phone_number": {
                "type": "string",
                "description": "Patient's phone number in E.164 format."
              }
            },
            "required": ["first_name", "last_name", "phone_number"]
          },
          "SearchPatientRequest": {
            "type": "object",
            "properties": {
              "phone_number": {
                "type": "string",
                "description": "Patient's phone number in E.164 format."
              },
              "first_name": {
                "type": "string",
                "description": "Patient's first name, as the caller spelled it. Used to verify the caller."
              },
              "last_name": {
                "type": "string",
                "description": "Patient's last name, as the caller spelled it. Used to verify the caller."
              }
            },
            "required": ["phone_number", "first_name", "last_name"]
          },
          "SearchAppointmentRequest": {
            "type": "object",
            "properties": {
              "phone_number": {
                "type": "string",
                "description": "Patient's phone number in E.164 format."
              },
              "first_name": {
                "type": "string",
                "description": "Patient's first name, as the caller spelled it. Used to verify the caller."
              },
              "last_name": {
                "type": "string",
                "description": "Patient's last name, as the caller spelled it. Used to verify the caller."
              }
            },
            "required": ["phone_number", "first_name", "last_name"]
          },
          "CancelAppointmentRequest": {
            "type": "object",
            "properties": {
              "appointment_id": {
                "type": "string",
                "description": "The ID of the appointment to cancel, from 'searchAppointment'."
              },
              "phone_number": {
                "type": "string",
                "description": "Patient's phone number in E.164 format."
              },
              "first_name": {
                "type": "string",
                "description": "Patient's first name, as the caller spelled it. Used to verify the caller."
              },
              "last_name": {
                "type": "string",
                "description": "Patient's last name, as the caller spelled it. Used to verify the caller."
              }
            },
            "required": ["appointment_id", "phone_number", "first_name", "last_name"]
          },
          "SearchAppointmentResponse": {
            "type": "object",
            "properties": {
              "appointments": {
                "type": "array",
                "items": {
                  "type": "object",
                  "properties": {
                    "appointment_id": {
                      "type": "string",
                      "description": "Unique ID of the appointment."
                    },
                    "appointment_time": {
                      "type": "string",
                      "description": "The clinic's local time of the appointment."
                    },
                    "doctor_name": {
                      "type": "string",
                      "description": "Name of the doctor."
                    },
                    "doctor_id": {
                      "type": "string",
                      "description": "UUID of the doctor this appointment is with. Use it to keep the same doctor when rescheduling."
                    }
                  }
                }
              },
              "message": {
                "type": "string",
                "description": "Summary of search results (e.g. 'Found 2 appointments')."
              }
            }
          },
          "CancelAppointmentResponse": {
            "type": "object",
            "properties": {
              "status": {
                "type": "string",
                "description": "Status of the cancellation (e.g. 'success', 'failed')."
              },
              "message": {
                "type": "string",
                "description": "Confirmation message or error reason."
              }
            }
          },
          "AvailabilityResponse": {
            "type": "object",
            "properties": {
              "available_slots": {
                "type": "array",
                "items": {
                  "type": "object",
                  "properties": {
                    "time": { "type": "string", "description": "Human readable time (e.g. 10:00 AM)" },
                    "iso": { "type": "string", "description": "ISO 8601 UTC time" },
                    "doctor_name": { "type": "string", "description": "Name of the doctor" },
                    "doctor_id": { "type": "string", "description": "UUID of the doctor. Use this for booking." }
                  }
                }
              },
              "message": {
                "type": "string"
              }
            }
          },
          "DoctorResponse": {
            "type": "object",
            "properties": {
              "doctor_id": {
                "type": "string"
              },
              "doctor_name": {
                "type": "string"
              },
              "message": {
                "type": "string"
              }
            }
          },
          "BookingResponse": {
            "type": "object",
            "properties": {
              "confirmation_code": {
                "type": "string",
                "nullable": True
              },
              "doctor_name": {
                "type": "string",
                "nullable": True,
                "description": "The doctor the appointment was really booked with. Tell the caller this name."
              },
              "status": {
                "type": "string"
              },
              "message": {
                "type": "string"
              }
            }
          },
          "PatientResponse": {
            "type": "object",
            "properties": {
              "patient_id": {
                "type": "string",
                "nullable": True
              },
              "first_name": {
                "type": "string",
                "nullable": True
              },
              "last_name": {
                "type": "string",
                "nullable": True
              },
              "last_doctor_name": {
                "type": "string",
                "nullable": True,
                "description": "Name of the doctor from the last appointment."
              },
              "last_doctor_id": {
                "type": "string",
                "nullable": True,
                "description": "UUID of the doctor from the last appointment."
              },
              "message": {
                "type": "string"
              }
            }
          }
        }
      }
    }

    # Check if tool already exists
    tools = list(tools_client.list_tools(parent=parent))
    existing_tool = next((t for t in tools if t.display_name == "ClinicTools"), None)
    
    # Try to find the correct enum value
    tool_type = getattr(dialogflow.Tool.ToolType, "OPEN_API_SPEC", None)
    if not tool_type:
         tool_type = getattr(dialogflow.Tool.ToolType, "OPEN_API", None)
    if not tool_type:
         # Fallback to CUSTOMIZED_TOOL (1) if OPEN_API is not found
         tool_type = 1 # dialogflow.Tool.ToolType.CUSTOMIZED_TOOL

    tool = dialogflow.Tool(
        display_name="ClinicTools",
        description="Tools for managing clinic appointments and patients.",
        open_api_spec=dialogflow.Tool.OpenApiTool(
            text_schema=json.dumps(openapi_schema),
            # The backend only accepts the Dialogflow service agent's ID token
            authentication=dialogflow.Tool.Authentication(
                service_agent_auth_config=dialogflow.Tool.Authentication.ServiceAgentAuthConfig(
                    service_agent_auth=dialogflow.Tool.Authentication.ServiceAgentAuthConfig.ServiceAgentAuth.ID_TOKEN
                )
            ),
        ),
        tool_type=tool_type
    )

    if existing_tool:
        print(f"Updating existing tool: {existing_tool.name}")
        tool.name = existing_tool.name
        tools_client.update_tool(tool=tool, update_mask={"paths": ["open_api_spec", "description"]})
    else:
        print("Creating new tool...")
        tools_client.create_tool(parent=parent, tool=tool)
        
    print("Tool 'ClinicTools' created/updated successfully.")

if __name__ == "__main__":
    create_tools()
