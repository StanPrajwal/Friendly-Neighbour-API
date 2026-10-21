import asyncio
import os
import sys
from datetime import datetime, timezone, timedelta
from sqlalchemy import select
from sqlalchemy.orm import selectinload

# Ensure project root is in sys.path
api_dir = os.path.abspath(os.path.dirname(__file__))
sys.path.insert(0, api_dir)

db_path = os.path.join(api_dir, "friendly_neighbour.db").replace("\\", "/")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"

from app.core.database import Base, engine, AsyncSessionLocal
from app.core.security import hash_password
from app.modules.users.models import User, UserRole, PlayerProfile, PlayerSportPreference, SkillLevel, Sport
from app.modules.venues.models import Venue
from app.modules.venues.repository import VenueRepository
from app.modules.users.repository import SportRepository
from app.modules.teams.models import Team, TeamMember, TeamRole
from app.modules.matches.models import (
    Match,
    MatchParticipant,
    MatchType,
    MatchStatus,
    ParticipantStatus,
    RuleMode,
)
from app.modules.notifications.models import Notification, NotificationType
from app.modules.feedback.models import Feedback

# Test Users definition
TEST_USERS_DATA = [
    {
        "email": "admin@friendlyneighbour.com",
        "full_name": "System Admin",
        "role": UserRole.ADMIN,
        "phone": "+919800000000",
        "bio": "Friendly Neighbour Community Superadmin & Platform Coordinator.",
        "city": "Bengaluru",
        "preferred_side": "Right-handed",
        "preferences": [
            {"sport_slug": "cricket", "skill": SkillLevel.ADVANCED, "pos": "All-Rounder"},
            {"sport_slug": "football", "skill": SkillLevel.ADVANCED, "pos": "Midfielder"},
        ],
    },
    {
        "email": "virat.captain@friendlyneighbour.com",
        "full_name": "Virat Kohli",
        "role": UserRole.CAPTAIN,
        "phone": "+919800000001",
        "bio": "Passionate Cricket Captain and top-order batter. Leading local community matches.",
        "city": "Bengaluru",
        "preferred_side": "Right-handed",
        "preferences": [
            {"sport_slug": "cricket", "skill": SkillLevel.ADVANCED, "pos": "Top-order Batsman", "sec_pos": "Medium Pacer"},
        ],
    },
    {
        "email": "sunil.captain@friendlyneighbour.com",
        "full_name": "Sunil Chhetri",
        "role": UserRole.CAPTAIN,
        "phone": "+919800000002",
        "bio": "Veteran Football Captain & Striker. Organizing weekly 5-a-side and 7-a-side turf games.",
        "city": "Bengaluru",
        "preferred_side": "Right-footed",
        "preferences": [
            {"sport_slug": "football", "skill": SkillLevel.ADVANCED, "pos": "Striker", "sec_pos": "Center Forward"},
        ],
    },
    {
        "email": "rohit.player@friendlyneighbour.com",
        "full_name": "Rohit Sharma",
        "role": UserRole.PLAYER,
        "phone": "+919800000003",
        "bio": "Aggressive opening batsman and pull-shot specialist. Weekend box cricketer.",
        "city": "Bengaluru",
        "preferred_side": "Right-handed",
        "preferences": [
            {"sport_slug": "cricket", "skill": SkillLevel.ADVANCED, "pos": "Opening Batsman", "sec_pos": "Off Spinner"},
        ],
    },
    {
        "email": "bumrah.player@friendlyneighbour.com",
        "full_name": "Jasprit Bumrah",
        "role": UserRole.PLAYER,
        "phone": "+919800000004",
        "bio": "Death-over yorker specialist. Always pumped for fast-paced night matches.",
        "city": "Bengaluru",
        "preferred_side": "Right-arm Fast",
        "preferences": [
            {"sport_slug": "cricket", "skill": SkillLevel.ADVANCED, "pos": "Fast Bowler", "sec_pos": "Lower-order Batter"},
        ],
    },
    {
        "email": "messi.player@friendlyneighbour.com",
        "full_name": "Lionel Messi",
        "role": UserRole.PLAYER,
        "phone": "+919800000005",
        "bio": "Attacking playmaker and free-kick taker. Love high-tempo turf matches.",
        "city": "Bengaluru",
        "preferred_side": "Left-footed",
        "preferences": [
            {"sport_slug": "football", "skill": SkillLevel.ADVANCED, "pos": "Attacking Midfielder", "sec_pos": "Right Winger"},
        ],
    },
    {
        "email": "neymar.player@friendlyneighbour.com",
        "full_name": "Neymar Jr",
        "role": UserRole.PLAYER,
        "phone": "+919800000006",
        "bio": "Skillful dribbler and flair winger looking for fun, competitive football games.",
        "city": "Bengaluru",
        "preferred_side": "Right-footed",
        "preferences": [
            {"sport_slug": "football", "skill": SkillLevel.INTERMEDIATE, "pos": "Left Winger", "sec_pos": "Attacking Midfielder"},
        ],
    },
    {
        "email": "rahul.allrounder@friendlyneighbour.com",
        "full_name": "Rahul Dravid",
        "role": UserRole.PLAYER,
        "phone": "+919800000007",
        "bio": "Dependable sports enthusiast. Enjoy tactical cricket defense and central midfield play.",
        "city": "Bengaluru",
        "preferred_side": "Right-handed",
        "preferences": [
            {"sport_slug": "cricket", "skill": SkillLevel.INTERMEDIATE, "pos": "Wicketkeeper-Batter"},
            {"sport_slug": "football", "skill": SkillLevel.INTERMEDIATE, "pos": "Central Midfielder"},
        ],
    },
    {
        "email": "arun.beginner@friendlyneighbour.com",
        "full_name": "Arun Kumar",
        "role": UserRole.PLAYER,
        "phone": "+919800000008",
        "bio": "Beginner looking to join casual weekend pickup matches to stay fit and make friends.",
        "city": "Bengaluru",
        "preferred_side": "Right-handed",
        "preferences": [
            {"sport_slug": "cricket", "skill": SkillLevel.BEGINNER, "pos": "All-Rounder"},
        ],
    },
]

COMMON_PASSWORD = "Password123!"


async def seed_data():
    print("Initializing Database tables...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        # 1. Seed Sports
        sport_repo = SportRepository(session)
        await sport_repo.seed_default_sports()

        # 2. Seed Venues
        venue_repo = VenueRepository(session)
        await venue_repo.seed_default_venues()
        await session.commit()

        # Load sports into a map
        sports_res = await session.execute(select(Sport))
        sports_map = {s.slug: s for s in sports_res.scalars().all()}
        print(f"Loaded {len(sports_map)} sports: {list(sports_map.keys())}")

        # Load venues
        venues_res = await session.execute(select(Venue))
        venues = venues_res.scalars().all()
        venues_map = {v.name: v for v in venues}
        first_cricket_venue = next((v for v in venues if "Cricket" in v.supported_sports), venues[0] if venues else None)
        first_football_venue = next((v for v in venues if "Football" in v.supported_sports), venues[0] if venues else None)

        # 3. Seed Users & Profiles
        user_entities = {}
        for u_data in TEST_USERS_DATA:
            email = u_data["email"].lower()
            existing_user_res = await session.execute(
                select(User)
                .where(User.email == email)
                .options(selectinload(User.profile).selectinload(PlayerProfile.sport_preferences))
            )
            existing_user = existing_user_res.scalars().first()

            if not existing_user:
                hashed_pw = hash_password(COMMON_PASSWORD)
                new_user = User(
                    email=email,
                    hashed_password=hashed_pw,
                    full_name=u_data["full_name"],
                    phone=u_data.get("phone"),
                    role=u_data["role"],
                    is_active=True,
                )
                session.add(new_user)
                await session.flush()

                # Create profile
                profile = PlayerProfile(
                    user_id=new_user.id,
                    bio=u_data.get("bio"),
                    city=u_data.get("city"),
                    preferred_side=u_data.get("preferred_side"),
                    avatar_url=f"https://api.dicebear.com/7.x/bottts/svg?seed={u_data['full_name'].replace(' ', '')}",
                )
                session.add(profile)
                await session.flush()

                # Add sport preferences
                for pref in u_data.get("preferences", []):
                    sport = sports_map.get(pref["sport_slug"])
                    if sport:
                        sport_pref = PlayerSportPreference(
                            profile_id=profile.id,
                            sport_id=sport.id,
                            skill_level=pref["skill"],
                            primary_position=pref.get("pos"),
                            secondary_position=pref.get("sec_pos"),
                        )
                        session.add(sport_pref)

                user_entities[email] = new_user
                print(f"  + Created User: {u_data['full_name']} ({email}) [{u_data['role'].value}]")
            else:
                user_entities[email] = existing_user
                print(f"  = User exists: {u_data['full_name']} ({email})")

        await session.commit()

        # 4. Seed Teams
        virat = user_entities.get("virat.captain@friendlyneighbour.com")
        sunil = user_entities.get("sunil.captain@friendlyneighbour.com")
        rohit = user_entities.get("rohit.player@friendlyneighbour.com")
        bumrah = user_entities.get("bumrah.player@friendlyneighbour.com")
        messi = user_entities.get("messi.player@friendlyneighbour.com")
        neymar = user_entities.get("neymar.player@friendlyneighbour.com")
        rahul = user_entities.get("rahul.allrounder@friendlyneighbour.com")
        arun = user_entities.get("arun.beginner@friendlyneighbour.com")

        cricket_sport = sports_map.get("cricket")
        football_sport = sports_map.get("football")

        cricket_team = None
        if virat and cricket_sport:
            stmt = select(Team).where(Team.slug == "bangalore-royal-strikers")
            team_res = await session.execute(stmt)
            cricket_team = team_res.scalars().first()
            if not cricket_team:
                cricket_team = Team(
                    name="Bangalore Royal Strikers",
                    slug="bangalore-royal-strikers",
                    description="Competitive Bengaluru cricket squad playing T20 & box cricket matches.",
                    sport_id=cricket_sport.id,
                    captain_id=virat.id,
                    city="Bengaluru",
                    is_recruiting=True,
                )
                session.add(cricket_team)
                await session.flush()

                # Add members
                session.add(TeamMember(team_id=cricket_team.id, user_id=virat.id, role=TeamRole.CAPTAIN))
                if rohit:
                    session.add(TeamMember(team_id=cricket_team.id, user_id=rohit.id, role=TeamRole.VICE_CAPTAIN))
                if bumrah:
                    session.add(TeamMember(team_id=cricket_team.id, user_id=bumrah.id, role=TeamRole.MEMBER))
                if rahul:
                    session.add(TeamMember(team_id=cricket_team.id, user_id=rahul.id, role=TeamRole.MEMBER))
                print("  + Created Team: Bangalore Royal Strikers (Cricket)")

        football_team = None
        if sunil and football_sport:
            stmt = select(Team).where(Team.slug == "bengaluru-blues-fc")
            team_res = await session.execute(stmt)
            football_team = team_res.scalars().first()
            if not football_team:
                football_team = Team(
                    name="Bengaluru Blues FC",
                    slug="bengaluru-blues-fc",
                    description="High energy turf football club. Playing weekly 5-a-side matches.",
                    sport_id=football_sport.id,
                    captain_id=sunil.id,
                    city="Bengaluru",
                    is_recruiting=True,
                )
                session.add(football_team)
                await session.flush()

                # Add members
                session.add(TeamMember(team_id=football_team.id, user_id=sunil.id, role=TeamRole.CAPTAIN))
                if messi:
                    session.add(TeamMember(team_id=football_team.id, user_id=messi.id, role=TeamRole.VICE_CAPTAIN))
                if neymar:
                    session.add(TeamMember(team_id=football_team.id, user_id=neymar.id, role=TeamRole.MEMBER))
                if rahul:
                    session.add(TeamMember(team_id=football_team.id, user_id=rahul.id, role=TeamRole.MEMBER))
                print("  + Created Team: Bengaluru Blues FC (Football)")

        await session.commit()

        # 5. Seed Matches
        now = datetime.now(timezone.utc)
        if virat and cricket_sport and first_cricket_venue:
            stmt = select(Match).where(Match.title == "Weekend Gully Cricket Championship")
            m_res = await session.execute(stmt)
            c_match = m_res.scalars().first()
            if not c_match:
                c_match = Match(
                    title="Weekend Gully Cricket Championship",
                    sport_id=cricket_sport.id,
                    creator_id=virat.id,
                    host_team_id=cricket_team.id if cricket_team else None,
                    match_type=MatchType.OPEN_COMMUNITY,
                    status=MatchStatus.OPEN,
                    match_format="Box Cricket",
                    team_size=6,
                    total_slots=12,
                    available_slots=7,
                    venue_id=first_cricket_venue.id,
                    venue_name=first_cricket_venue.name,
                    venue_address=first_cricket_venue.address,
                    city=first_cricket_venue.city,
                    scheduled_start_time=now + timedelta(days=2, hours=10),
                    skill_level="ALL",
                    rule_mode=RuleMode.CASUAL,
                    custom_rules={
                        "one_tip_one_hand": True,
                        "box_boundaries": True,
                        "last_man_standing": True,
                        "max_overs": 8,
                    },
                    rules_or_notes="Bring white sports shoes! Tennis ball box cricket rules apply.",
                )
                session.add(c_match)
                await session.flush()

                # Participants
                for p_user in [virat, rohit, bumrah, rahul, arun]:
                    if p_user:
                        session.add(MatchParticipant(
                            match_id=c_match.id,
                            user_id=p_user.id,
                            status=ParticipantStatus.CONFIRMED,
                        ))
                print("  + Created Match: Weekend Gully Cricket Championship")

        if sunil and football_sport and first_football_venue:
            stmt = select(Match).where(Match.title == "Friday Night 5-a-side Turf Clash")
            m_res = await session.execute(stmt)
            f_match = m_res.scalars().first()
            if not f_match:
                f_match = Match(
                    title="Friday Night 5-a-side Turf Clash",
                    sport_id=football_sport.id,
                    creator_id=sunil.id,
                    host_team_id=football_team.id if football_team else None,
                    match_type=MatchType.OPEN_COMMUNITY,
                    status=MatchStatus.OPEN,
                    match_format="5-a-side",
                    team_size=5,
                    total_slots=10,
                    available_slots=6,
                    venue_id=first_football_venue.id,
                    venue_name=first_football_venue.name,
                    venue_address=first_football_venue.address,
                    city=first_football_venue.city,
                    scheduled_start_time=now + timedelta(days=1, hours=19),
                    skill_level="INTERMEDIATE",
                    rule_mode=RuleMode.CASUAL,
                    custom_rules={
                        "rolling_substitutions": True,
                        "no_offside": True,
                        "match_duration_minutes": 50,
                    },
                    rules_or_notes="Turf shoes only. Bibs provided at venue.",
                )
                session.add(f_match)
                await session.flush()

                for p_user in [sunil, messi, neymar, rahul]:
                    if p_user:
                        session.add(MatchParticipant(
                            match_id=f_match.id,
                            user_id=p_user.id,
                            status=ParticipantStatus.CONFIRMED,
                        ))
                print("  + Created Match: Friday Night 5-a-side Turf Clash")

        # 6. Seed Sample Notifications
        if virat and rohit:
            session.add(Notification(
                user_id=rohit.id,
                type=NotificationType.TEAM_INVITATION,
                title="Added to Bangalore Royal Strikers",
                message="Virat Kohli assigned you as VICE_CAPTAIN for Bangalore Royal Strikers.",
                is_read=False,
            ))
        if sunil and messi:
            session.add(Notification(
                user_id=messi.id,
                type=NotificationType.TEAM_INVITATION,
                title="Added to Bengaluru Blues FC",
                message="Sunil Chhetri assigned you as VICE_CAPTAIN for Bengaluru Blues FC.",
                is_read=False,
            ))
        if arun:
            session.add(Notification(
                user_id=arun.id,
                type=NotificationType.MATCH_DETAILS_UPDATED,
                title="Match Confirmed",
                message="Your spot for 'Weekend Gully Cricket Championship' is confirmed!",
                is_read=True,
            ))

        # 7. Seed Sample Feedback
        feedback_exists = (await session.execute(select(Feedback))).first()
        if not feedback_exists and arun:
            session.add(Feedback(
                user_id=arun.id,
                category="SUGGESTION",
                title="Add player skill matching filter",
                message="It would be awesome to filter open matches by skill level so beginners can easily find beginner games.",
                contact_email="arun.beginner@friendlyneighbour.com",
            ))

        await session.commit()
        print("\nSeed successfully finished! All test users, profiles, teams, and matches created.")


if __name__ == "__main__":
    asyncio.run(seed_data())
