from groq_llama import GroqLLM  
from dotenv import load_dotenv
import os
from master_agent import MasterAgent

load_dotenv()

def main():
    # Initialize LLM instance with the API key (ensure the env var is set or pass directly)
    llm = GroqLLM(api_key = os.environ.get("GROQ_API_KEY"))

    backstory = """
    Member Snapshot:
    Preferred name: Rohan Patel
    DOB/Age/Gender: 12 March 1979, 46, Male
    Residence & Travel: Lives in Singapore; frequently travels to UK, US, South Korea, Jakarta
    Occupation: Regional Head of Sales, FinTech (frequent travel, high-stress demands)
    Personal assistant: Sarah Tan

    Core Outcomes & Timelines:
    1. Reduce risk of heart disease (healthy cholesterol & BP) by Dec 2026
    2. Enhance cognitive function & focus for high-demand work by Jun 2026
    3. Annual full-body screenings starting Nov 2025
    Motivations: Family history of heart disease; long-term career performance; be present for children
    Success metrics: Blood markers, cognitive scores, Garmin sleep data, stress resilience (HRV)

    Behavioural & Psychosocial:
    Personality: Analytical, driven, efficiency & evidence-based
    Stage: Highly motivated but time-constrained; needs concise, data-driven plans
    Support: Wife, 2 young kids, home cook for nutrition
    Mental health: No formal history; manages stress via exercise

    Tech Stack & Data Feeds:
    Wearables: Garmin (runs), considering Oura Ring
    Health apps: Trainerize, MyFitnessPal, Whoop
    Data sharing: Full Garmin + new wearables
    Reporting: Monthly trends; quarterly deep-dive

    Service & Communication:
    Channels: Updates via PA (Sarah) for scheduling
    Response time: 24–48 hrs for non-urgent; urgent → PA → wife
    Detail preference: Executive summary with optional granular data
    Language/Culture: English; Indian cultural background

    Scheduling & Logistics:
    Weekly routine: Morning exercise (20 min), occasional runs
    Travel: At least biweekly; flexible scheduling with time-zone awareness
    Appointments: Prefers virtual; open to on-site for assessments
    Transport: Self-arranged
    """

    elyx_system = MasterAgent(llm, backstory)
    elyx_system.run_conversation()

    # concierge = create_health_concierge(llm, backstory)
    # concierge.run_interactive_session()

if __name__ == "__main__":
    main()
