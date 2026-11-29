
import os
from sqlalchemy import create_engine, Column, Integer, String, Text
from sqlalchemy.orm import declarative_base, sessionmaker
URL=os.getenv("DATABASE_URL") or "sqlite:///./reliefnet.db"
engine=create_engine(URL, connect_args={"check_same_thread":False} if URL.startswith("sqlite") else {})
Session=sessionmaker(bind=engine); Base=declarative_base()
class SimRecord(Base):
    __tablename__="simulations"; id=Column(Integer,primary_key=True); name=Column(String,default="reliefnet"); mode=Column(String); status=Column(String,default="idle"); config=Column(Text,default="{}")
Base.metadata.create_all(engine)
