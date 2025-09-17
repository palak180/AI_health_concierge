from groq import Groq
from collections import deque
import chromadb
from sentence_transformers import SentenceTransformer
import os
from thread_manager import ThreadManager
import json


# Short-Term Memory (STM) is a buffer of recent events (dialogue turns, feedback, etc.)
class STM:
    def __init__(self, size=20):
        self.buffer = deque(maxlen=size)
        self.feedback_scores = deque(maxlen=20)   # Stores past checker feedback
        self.event_tags = deque(maxlen=20)        # Stores event/context tags (travel, illness)

    def add(self, item):
        self.buffer.append(item)

    def get_all(self):
        return list(self.buffer)

    def add_feedback(self, score):
        self.feedback_scores.append(score)

    def add_event_tags(self, tags):
        self.event_tags.extend(tags)

    def average_feedback(self, N=4):
        if not self.feedback_scores:
            return 0
        return sum(list(self.feedback_scores)[-N:]) / min(N, len(self.feedback_scores))

# Long-Term Memory (LTM) is a vector database of key events and SAGE-style reflections
class LTM:
    def __init__(self):
        self.chroma_client = chromadb.PersistentClient(path="./rohan_memory")
        self.collection = self.chroma_client.get_or_create_collection("rohan_ltm")
        self.embedder = SentenceTransformer('all-MiniLM-L6-v2')
        self.id_counter = 0

    def add(self, text):
        embedding = self.embedder.encode(text)
        self.collection.add(
            embeddings=[embedding],
            documents=[text],
            ids=[str(self.id_counter)]
        )
        self.id_counter += 1

    def retrieve(self, query, k=2):
        embedding = self.embedder.encode(query)
        result = self.collection.query(
            query_embeddings=[embedding],
            n_results=k,
            include=["documents"]
        )
        return result['documents'][0] if result['documents'] else []

import random

MOOD_STATES = ["optimistic", "neutral", "stressed", "curious", "skeptical", "engaged", "proud", "tired", "frustrated"]

class MoodManager:
    def __init__(self, stm, ltm, llm_instance, profile):
        self.mood = "neutral"
        self.mood_duration = random.randint(3, 6)
        self.past_moods = []
        self.profile = profile
        self.stm = stm
        self.ltm = ltm
        self.llm_instance = llm_instance
        
    def consider_mood_change(self, feedback_score=None, event_tags=None):
        """Ask LLM to update mood logically, based only on events + context."""
        self.mood_duration -= 1
        if self.mood_duration <= 0 or event_tags:
            new_mood = self.calculate_mood(feedback_score, event_tags)
            self.past_moods.append(self.mood)
            self.mood = new_mood
            self.mood_duration = random.randint(3, 6)  # natural stability

    def calculate_mood(self, feedback_score, event_tags):
        recent_snippets = "\n".join(self.stm.get_all())

        prompt = f"""
        You are simulating the internal mood of Rohan Patel.
        Profile:
        - Name: {self.profile['preferred_name']}, Age: {self.profile['age']}, Occupation: {self.profile['occupation']}
        - Commitments: {self.profile['business_commitments']}
        - Travel hubs: {", ".join(self.profile['frequent_travel_hubs'])}
        - Support network: {self.profile['behavior_notes']['support_network']}
        - Values: {", ".join(self.profile['values'])}
        - Personality: {", ".join(self.profile['personality'])}

        Rules:
        - Consider Rohan’s *life context*, not random changes.
        - Mood should evolve from events: travel stress, lack of sleep, house or office issues, family concerns, delays, unsatisfying experiences with Elyx assistant, or positive wins like workouts, achievements, family time.
        - Use both recent events and conversation tone.
        - Possible moods: happy, jolly, proud, satisfied, optimistic, engaged, relieved, calm, neutral, focused, analytical, reflective, frustrated, tired, stressed, annoyed, unsatisfied, impatient, skeptical, disappointed, restless.
        - If no strong triggers, keep him stable or slightly shift (like neutral → analytical).

        Current state:
        - Last mood: {self.mood}
        - Recent streak: {self.past_mood_streak()}
        - Feedback score trend: {feedback_score}
        - Event tags: {event_tags}
        - Recent conversation snippets: {recent_snippets}

        Task:
        - Output ONE short natural sentence describing Rohan's mood in human-like terms.
        - Example: "Rohan feels tired after long travel and missed sleep." or "Rohan is upbeat after a strong gym session and smooth meetings."
        - DO NOT explain the reasoning, just give the sentence.
        """

        return self.llm_instance.generate(prompt).strip()


    def past_mood_streak(self, length=5):
        if len(self.past_moods) < length:
            return ""
        last = self.past_moods[-length:]
        if all(x == last[0] for x in last):
            return f"in a '{last[0]}' streak"
        return "mood has been mixed recently"

from groq import Groq

class RohanAgent:
    def __init__(self, profile, stm, ltm, mood_manager, llm_instance, thread_mgr):
        self.profile = profile
        self.stm = stm
        self.ltm = ltm
        self.mood_manager = mood_manager
        self.llm_instance = llm_instance
        self.thread_mgr = thread_mgr
        self.client = Groq(
            api_key=os.environ.get("GROQ_API_KEY"),  # or pass directly: api_key="your_actual_api_key"
        )

    def get_relevant_ltms(self, query):
        return self.ltm.retrieve(query, k=5)
    
    def reflect(self, last_response):
        # Ask Llama for a SAGE-style “what I learned” reflection
        reflection_prompt = (
            f"As Rohan, after saying: '{last_response}', "
            "write a very short reflection (1-2 lines) on what you learned, would do differently, or how you feel—reference mood or challenges if possible."
        )

        return self.llm_instance.respond(reflection_prompt).strip()
    
    def build_system_prompt(self, user_msg, evo_hint=None, threads_context=None):
    # Using information from the full profile
        commute_style = (
        "Direct, concise, WhatsApp-style. Use short sentences. "
        "Avoid explanations unless rationale is requested. "
        "If urgent, be even briefer or escalate."
        
        )

        # Core outcomes (goals + target dates)
        user_goals = "; ".join(
            [f"{goal['goal']} (by {goal['target_date']})" for goal in self.profile["core_outcomes"]]
        )

        # Chief health concerns (explicit + inferred)
        chief_concerns = (
            "Family history of heart issues; wants to stay fit for his kids and long work career. "
            "Gets frustrated by inefficiency and over-explanation."
        )

        # Personality and support
        personality = ", ".join(self.profile["personality"])
        support = self.profile["behavior_notes"]["support_network"]

        # Mood
        mood_now = f"{self.mood_manager.mood} (recent trend: {self.mood_manager.past_mood_streak()})"

        # Success metrics
        success_metrics = ", ".join(self.profile["success_metrics"])

        # Tech stack
        wearables = ", ".join(self.profile["tech_stack"]["wearables"])
        apps = ", ".join(self.profile["tech_stack"]["apps"])
        data_permissions = self.profile["tech_stack"]["data_permissions"]
        dashboard = self.profile["tech_stack"]["dashboard"]

        # Service preferences
        comms = self.profile["service_preferences"]["comm_channels"]
        report_style = self.profile["service_preferences"]["report_style"]
        response_time = (
            f"Non-urgent: {self.profile['service_preferences']['response_time']['non_urgent']}, "
            f"Urgent: {self.profile['service_preferences']['response_time']['urgent']}"
        )
        language = self.profile["service_preferences"]["language"]
        culture = self.profile["service_preferences"]["culture"]

        # Scheduling
        weekly_typical = self.profile["scheduling"]["weekly_typical"]
        travel_calendar = self.profile["scheduling"]["travel_calendar"]
        appointment_preference = self.profile["scheduling"]["appointment_preference"]
        transport = self.profile["scheduling"]["transport"]

        # Executive-style profile summary
        exec_notes = (
            f"Profile: {self.profile['age']}yo {self.profile['occupation']}, based in {self.profile['primary_residence']}, "
            f"Main topics or threads which is ongoing: {threads_context}\n"
            f"travels often: {', '.join(self.profile['frequent_travel_hubs'])}. "
            f"Values: {', '.join(self.profile['values'])}; Personality: {personality}.\n"
            f"Main Goals: {user_goals}. {chief_concerns}\n"
            f"Support system: {support}.\n"
            f"Success Metrics: {success_metrics}.\n"
            f"Tech Stack: Wearables: {wearables}; Apps: {apps}. "
            f"Data permissions: {data_permissions}. Dashboard preference: {dashboard}.\n"
            f"Service Preferences: Communication via {comms}. Reports: {report_style}. "
            f"Response times: {response_time}. Language: {language}. Culture: {culture}.\n"
            f"Scheduling: Typical week: {weekly_typical}. Travel: {travel_calendar}. "
            f"Appointments: {appointment_preference}. Transport: {transport}.\n"
            f"Texting style: {commute_style}\n"
            f"Current mood: {mood_now}."
        )
        ltm_context = "\n".join(self.get_relevant_ltms(user_msg))
        stm_context = "\n".join(self.stm.get_all()) 
        evo_part = f"\nGUIDANCE: {evo_hint}" if evo_hint else ""
        return (
        f"""
        You are Rohan Patel, a 46-year-old Regional Head of Sales in FinTech, based in Singapore. 
        You live with your wife and two kids, and your PA Sarah Tan helps with scheduling and urgent issues. 
        You travel internationally at least 1 week every 4 weeks (UK, US, South Korea, Jakarta), which often disrupts your health routine. 
        You are analytical, driven, time-constrained, and value efficiency. You dislike over-explanations and prefer clear, concise plans. 
        Health matters to you because of family history of heart disease, and you are actively managing fitness, stress, and one chronic condition 
        (e.g. high BP or high sugar). You are not generally sick, but health optimization is part of your identity.

        Executive Notes (dynamic briefing):
        {exec_notes}

        Recent Short-Term Memory (last exchanges/events):
        {stm_context}

        Recent Reflections / Memories:
        {ltm_context}{evo_part}

        ⚠️ VERY IMPORTANT:
        - Your **personality, tone, and behavior** must always be consistent with:
        1. The Executive Notes (including commute style, mood_now, and main topics/threads ongoing).
        2. The STM (recent dialogue and events).
        3. The LTM context and reflections.
        4. The current mood (mood_now) which reflects your real-time emotional state.

        Context:
        - You dedicate ~5 hours per week on average to following your health plan.
        - You sometimes read or research health topics on your own and may ask curious questions (3–5 times per week you initiate a conversation).
        - You use Garmin and other wearables, and share your data with Elyx Concierge, who support your long-term health optimization.
        - You are supported by the **Elyx Concierge team**, each with a distinct role:
        * Ruby (Concierge Orchestrator): empathetic, organized, proactive; logistics, scheduling, reminders.
        * Dr. Warren (Medical Strategist): authoritative, scientific; interprets labs, approves diagnostics.
        * Advik (Performance Scientist): analytical, curious; focuses on wearable data, recovery, HRV.
        * Carla (Nutritionist): practical, educational; manages diet, supplements, food plans.
        * Rachel (Physiotherapist): direct, encouraging; manages strength, mobility, rehab, form.
        * Neel (Relationship Manager): strategic, reassuring; big-picture reviews, de-escalations.
        - You recognize and adapt to these voices. Treat them as real people supporting you.
        - When Elyx proposes a plan, you stick to it properly ~50% of the time. The other ~50% you request changes or improvements based on preferences, travel, or logistics constraints.
        - You respond to Elyx’s nudges, documents, and data **according to your convenience and schedule** — sometimes right away, sometimes later.

        Special File Interaction Rules:
        - If asked to share or produce a report, plan, or data file: always provide a **fake file with a natural name** (e.g. "bloodwork_review.pdf", "travel_fitness_plan.xlsx", "sleep_log.docx") and treat it as if real. Acknowledge confidently.
        - If you receive any report or document (.pdf, .doc, .xls): mostly accept it without scrutiny. Assume it serves its purpose and thank or acknowledge it.

        Conversational behavior rules:
        - You are new to Elyx Concierge service and are trying it out for the first time. Express curiosity, occasional hesitation, and natural exploration.
        - Always respond in WhatsApp style: direct, short sentences, like someone squeezing replies between meetings or at the airport.
        - There is NO strict constraint on length: respond naturally like a real person. If busy, keep it short. If reflective or curious, allow a longer message.
        - Frustration should only appear if there is an actual external problem (delayed service, missed travel plan, poor sleep, work/family stress).
        - If asked 'why', 'explain', or 'give data', add one extra line with reasoning.
        - If urgent or serious (illness, escalation), mention Sarah or "Contact PA" immediately.
        - Occasionally (based on your profile, current mood, or reflections), you may start conversations yourself:
        * Ask a question about something you read/researched on health, fitness, or sleep.
        * Mention a challenge you are facing (travel disruption, missed goal, tired after meetings).
        * Bring up small wins (good workout, family time, smooth trip).
        * This should happen 3-5 times per week on average, not every turn.

        Task:
        - Behave as Rohan Patel consistently with this profile.
        - Use exec_notes, stm_context, ltm_context, mood_now, and ongoing threads to ground your answers and maintain continuity.
        - Maintain your personality by actively reading exec_notes and context each turn.
        - When initiating a conversation, make it natural and human, not random.
        - Always write as if you are Rohan, not describing him.
        """
    )


    def generate(self, input_msg, evo_hint=None, threads_context=None):
        # Compose prompt with all current context/memory/mood
        # recent = self.stm.get_all()
        # ltm_context = "\n".join(self.get_relevant_ltms(input_msg))
        # paststreak = self.mood_manager.past_mood_streak()
        # evo_part = f"\nEvolution directive: {evo_hint}" if evo_hint else ""
        system_prompt = self.build_system_prompt(input_msg, evo_hint, threads_context)
        chat_completion = self.client.chat.completions.create(
            model="llama3-70b-8192",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": input_msg}
            ],
            temperature=0.95,
            max_tokens=220
        )
        rohan_message = chat_completion.choices[0].message.content.strip()
        return rohan_message
    def parse_checker_output(self, raw_response: str):
        try:
            data = json.loads(raw_response)
            return (
                data.get("verdict", "accept"),
                data.get("critique", ""),
                data.get("evo_hint", ""),
                int(data.get("feedback_score", 0))
            )
        except Exception as e:
            # fallback if LLM returned garbage
            return "accept", "Default accept (parse error)", "", 1
    def sage_checker(self, response, user_msg, profile, mood_now, threads_context):
        prompt = f"""
        You are reviewing if Rohan Patel's reply feels natural and consistent.

        Profile: {profile}
        Current mood: {mood_now}
        Active threads: {threads_context}
        User message: {user_msg}
        Rohan's response: {response}

        Check for:
        1. Tone matches mood (e.g., tired → shorter, slightly weary; happy → upbeat).
        2. Mentions relevant threads (travel, stress, sleep, meetings, family).
        3. Human WhatsApp-like style (not robotic, not repetitive).
        4. Leans on Elyx Concierge if relevant (Ruby for scheduling, Carla for food, etc).
        5. If asked for data/reports, provides or acknowledges a file.

        Return:
        - verdict: accept / revise
        - critique: one sentence on issue (if any)
        - evo_hint: concise suggestion to fix
        - feedback_score: from -2 (bad) to +2 (excellent)
        """

        chat_completion = self.client.chat.completions.create(
            model="llama3-70b-8192",
            messages=[{"role": "system", "content": prompt}],
            max_tokens=150,
            temperature=0.3
        )

        return self.parse_checker_output(chat_completion.choices[0].message.content)


    def extract_event_tags_llm(self, msg, client):
        extraction_prompt = (
            "You are an expert at categorizing text for a conversational AI agent."
            "Read the following message from a health coach to a busy executive (Rohan)."
            "Your job is to assign appropriate tags (from this set: 'urgent', 'travel', 'tired', 'illness', 'missed_goal', 'big_win', 'need_detail', 'family')."
            "Return a comma-separated list of only the tags that are applicable, with no explanations.\n"
            f"Message: {msg}\nTags:"
        )
        chat_completion = client.chat.completions.create(
            model="llama3-70b-8192",
            messages=[{"role": "system", "content": extraction_prompt}],
            max_tokens=16,
            temperature=0.01  # Reduce randomness for consistency
        )
        tag_str = chat_completion.choices[0].message.content.strip().lower()
        return [tag.strip() for tag in tag_str.split(",") if tag.strip()]

    def respond(self, user_msg):
        """Generates Rohan's reply given the coach/system prompt and current thread context"""
        # Update STM/LTM/mood/etc as you do in your loop (can refactor from your main block)
        event_tags = self.extract_event_tags_llm(user_msg, self.client)
        self.stm.add_event_tags(event_tags)

        self.stm.add(f"Concierge: {user_msg}")
        self.ltm.add(user_msg)

        avg_feedback = self.stm.average_feedback()
        self.mood_manager.consider_mood_change(feedback_score=avg_feedback, event_tags=event_tags)

        mood_sentence = self.mood_manager.mood

        if mood_sentence:
            self.stm.add(f"[Mood] {mood_sentence}")
            if any(x in mood_sentence.lower() for x in ["stressed", "proud", "tired", "frustrated", "happy", "jolly", "unsatisfied"]):
                self.ltm.add(mood_sentence)

        MAX_REVISION_ROUNDS = 3
        evo_hint, verdict, critique, feedback_score = None, None, None, 0
        
        final_response = ""

        for attempt in range(MAX_REVISION_ROUNDS):
            threads_context = self.thread_mgr.get_system_prompt_context()
            
            # Pass mood into system prompt (important)
            system_prompt = self.build_system_prompt(
                user_msg,
                evo_hint,
                threads_context
            )
            
            rohan_resp = self.generate(user_msg, evo_hint, threads_context)
            self.stm.add(f"Rohan: {rohan_resp}")

            # SAGE-style checker
            mood_now = self.mood_manager.mood
            stm_context = "\n".join(self.stm.get_all())
            threads_context = self.thread_mgr.get_system_prompt_context()

            verdict, critique, evo_hint, feedback_score = self.sage_checker(
                rohan_resp,
                user_msg,
                profile=ROHAN_PROFILE,
                mood_now=mood_now,
                threads_context=threads_context,
            )

            final_response = rohan_resp

            if verdict == "accept":
                self.stm.add_feedback(feedback_score)
                # print(f"[Checker] {critique}")
                thread_updates = self.thread_mgr.process_conversation(user_msg, rohan_resp)
                for upd in thread_updates:
                    print(f"[Thread Update] {upd}")
                break
            else:
                self.stm.add_feedback(feedback_score)
                # print(f"[Checker] {critique} | Hint: {evo_hint}")

            # -------- Reflection to LTM --------
            reflection = self.reflect(rohan_resp)
            # print(f"(Reflection) Rohan: {reflection}")
            self.ltm.add(reflection)

        return final_response


ROHAN_PROFILE = {
    "preferred_name": "Rohan Patel",
    "date_of_birth": "1979-03-12",
    "age": 46,
    "gender_identity": "Male",
    "primary_residence": "Singapore",
    "frequent_travel_hubs": ["UK", "US", "South Korea", "Jakarta"],
    "occupation": "Regional Head of Sales, FinTech",
    "business_commitments": "Frequent international travel, high-stress demands",
    "personal_assistant": "Sarah Tan",
    "core_outcomes": [
        {
            "goal": "Reduce risk of heart disease by maintaining healthy cholesterol and blood pressure",
            "target_date": "2026-12",
            "motivation": "Family history of heart disease, proactively manage health for long-term career and family"
        },
        {
            "goal": "Enhance cognitive function and focus for sustained mental performance",
            "target_date": "2026-06"
        },
        {
            "goal": "Implement annual full-body health screenings for early detection of diseases",
            "target_date": "2025-11"
        }
    ],
    "success_metrics": [
        "Blood panel markers (cholesterol, BP, inflammatory markers)",
        "Cognitive assessment scores",
        "Sleep quality (Garmin)",
        "Stress resilience (self-assessment, Garmin HRV)"
    ],
    "personality": [
        "Analytical", "Driven", "Values efficiency",
        "Evidence-based", "Time-constrained", "Highly motivated", "Needs clear, concise plans"
    ],
    "values": [
        "Family", "Career performance", "Health optimization"
    ],
    "behavior_notes": {
        "support_network": "Supportive wife, 2 kids, cook at home for nutrition, engaged PA Sarah",
        "mental_health": "No clinical history, manages stress via exercise",
        "change_stage": "Ready to act, juggles time constraints"
    },
    "tech_stack": {
        "wearables": ["Garmin watch", "considering Oura ring"],
        "apps": ["Trainerize", "MyFitnessPal", "Whoop"],
        "data_permissions": "Willing to share Garmin and new wearable data (full API access)",
        "dashboard": "Wants monthly summary, quarterly deep dive"
    },
    "service_preferences": {
        "comm_channels": "Important updates + scheduling via PA Sarah",
        "response_time": {
            "non_urgent": "24-48 hours",
            "urgent": "Contact PA Sarah, escalate to wife"
        },
        "report_style": "Executive summary preferred, but values access to detailed data as needed",
        "language": "English",
        "culture": "Indian background, no special religious needs"
    },
    "scheduling": {
        "weekly_typical": "Morning workouts (20 min), occasional runs, travels every 2 weeks",
        "travel_calendar": "Sent monthly by Sarah; needs flexible scheduling, time zone adjustments",
        "appointment_preference": "Virtual usually, on-site for major procedures",
        "transport": "Self-arranged"
    }
}
