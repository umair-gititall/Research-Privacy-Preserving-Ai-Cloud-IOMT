from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Optional
from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from fastapi_users.authentication import JWTStrategy, strategy
from sqlalchemy import DateTime, ForeignKey, Integer, String, func, select, update
from sqlalchemy.orm import DeclarativeBase, mapped_column, Mapped
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from Predictive_Model import ml_predictor
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.backends import default_backend
import numpy as np
import jwt
import time
import hashlib
import base64


API = "Password"
SECRET = "This is my secret"
DATABASE = "mysql+aiomysql://root:Password@localhost/iot_db"
LIFETIME = 2592000
engine = create_async_engine(DATABASE, echo=True)

SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

async def get_db():
    async with SessionLocal() as session:
        yield session
        await session.commit()

class Base(DeclarativeBase):
    pass

class Device(Base):
    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_request: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())
    current_token: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)

class TokenHistory(Base):
    __tablename__ = "token_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id"), nullable=False)
    token_string: Mapped[str] = mapped_column(String(1024), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    abandoned_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

class TokenData(Base):
    __tablename__ = "token_data"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token: Mapped[int] = mapped_column(ForeignKey("token_history.id"))
    spo2: Mapped[str] = mapped_column(String(255))
    heart_rate: Mapped[str] = mapped_column(String(255))
    bp_systolic: Mapped[str] = mapped_column(String(255)) # Added
    bp_diastolic: Mapped[str] = mapped_column(String(255)) # Added
    timestamp: Mapped[datetime] = mapped_column(DateTime, default= func.now())
    


class Data(BaseModel):
    device_id: str
    spo2: str
    heart_rate: str
    bp_systolic: str  # Added
    bp_diastolic: str # Added
    timestamp: int = Field(default_factory=lambda:int(time.time()))

@asynccontextmanager
async def lifespan(app:FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield

app = FastAPI(lifespan=lifespan)
    
@app.get('/auth')
async def register(devid: str, api:str = Header(...), db: AsyncSession = Depends(get_db)):
    if api != API:
        raise HTTPException(status_code=401, detail="Invalid API Key")
    strategy = JWTStrategy(secret=SECRET, lifetime_seconds=LIFETIME)

    class UserObj: id = devid
    token_str = await strategy.write_token(UserObj())

    device = await db.get(Device, devid)
    if not device:
        db.add(Device(id=devid, current_token=token_str))
    else:
        await db.execute(
            update(TokenHistory)
            .where(TokenHistory.device_id == devid, TokenHistory.abandoned_at == None).values(abandoned_at = func.now())
        )
        device.current_token = token_str
    db.add(TokenHistory(
        device_id=devid,
        token_string = token_str,
        created_at=func.now()
    ))

    return {
        "access_token":token_str,
        "token_type":"bearer",
        "device_id": devid
         }


auth_scheme = HTTPBearer()

async def verify_token(token: HTTPAuthorizationCredentials = Depends(auth_scheme), ):
    try:
        payload = jwt.decode(
            token.credentials, 
            SECRET, 
            audience="fastapi-users:auth", 
            algorithms=["HS256"]
        )
        
        devid = payload.get("sub")
        if not devid:
            raise HTTPException(status_code=401, detail="Token missing device ID")
            
        return devid

    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

@app.post('/vitals')
async def addVitals(data:Data, db: AsyncSession = Depends(get_db), devid: str = Depends(verify_token)):
    result = await db.execute(
        select(TokenHistory.id).where(TokenHistory.device_id == devid, TokenHistory.abandoned_at == None)
    )
    history_id = result.scalar_one_or_none()

    if not history_id:
        raise HTTPException(status_code=401, detail = "No active session")
    db.add(TokenData(token=history_id, spo2=data.spo2, heart_rate=data.heart_rate, bp_systolic=data.bp_systolic, bp_diastolic=data.bp_diastolic))
    return {'status':'success'}


def decrypt_vital(encrypted_b64_str: str, key: bytes) -> int:
    if not encrypted_b64_str:
        return 0
        
    try:
        encrypted_bytes = base64.b64decode(encrypted_b64_str)

        iv = b'\x00' * 16
        cipher = Cipher(algorithms.AES(key), modes.CBC(iv), backend=default_backend())
        decryptor = cipher.decryptor()
        
        padded_data = decryptor.update(encrypted_bytes) + decryptor.finalize()
        
        unpadder = padding.PKCS7(128).unpadder()
        data = unpadder.update(padded_data) + unpadder.finalize()
        
        return int(data.decode('utf-8'))
        
    except Exception as e:
        print(f"Decryption failed for value: {encrypted_b64_str}. Error: {e}")
        return 0

@app.get('/predict')
async def get_medical_prediction(
    db: AsyncSession = Depends(get_db), 
    devid: str = Depends(verify_token)
):    
    query = (
        select(
            TokenData.spo2, 
            TokenData.heart_rate, 
            TokenData.bp_systolic, 
            TokenData.bp_diastolic
        )
        .join(TokenHistory, TokenData.token == TokenHistory.id)
        .where(TokenHistory.device_id == devid)
        .where(TokenHistory.abandoned_at == None)
    )
    
    raw_data = await db.execute(query)
    vitals_rows = raw_data.all()
    if not vitals_rows:
        raise HTTPException(status_code=404, detail="No vitals recorded.")

    backend_aes_key = hashlib.sha256(devid.encode('utf-8')).digest()
    
    decrypted_vitals = []
    for row in vitals_rows:
        decrypted_row = [
            decrypt_vital(row.spo2, backend_aes_key),
            decrypt_vital(row.heart_rate, backend_aes_key),
            decrypt_vital(row.bp_systolic, backend_aes_key),
            decrypt_vital(row.bp_diastolic, backend_aes_key)
        ]
        
        if decrypted_row[0] == 0:
            continue
            
        decrypted_vitals.append(decrypted_row)

    if not decrypted_vitals:
        raise HTTPException(status_code=400, detail="No valid encrypted data found.")

    vitals_array = np.array(decrypted_vitals)
    result = ml_predictor.predict_risk(vitals_array)

    return {
        "device_id": devid,
        "status": "Analysis Complete",
        "results": result
    }