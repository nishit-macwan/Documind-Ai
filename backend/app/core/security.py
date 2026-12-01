from datetime import datetime, timedelta, timezone
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db
from app.models.models import User
import base64, hashlib, hmac, json, os

oauth2_scheme = OAuth2PasswordBearer(tokenUrl='/api/v1/auth/login')
def _b64(data: bytes) -> str: return base64.urlsafe_b64encode(data).decode().rstrip('=')
def _unb64(value: str) -> bytes: return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))
def hash_password(password: str) -> str:
    salt=os.urandom(16); rounds=310_000; derived=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,rounds)
    return f'pbkdf2_sha256${rounds}${_b64(salt)}${_b64(derived)}'
def verify_password(password: str, hashed: str) -> bool:
    try:
        scheme,rounds,salt,expected=hashed.split('$'); actual=hashlib.pbkdf2_hmac('sha256',password.encode(),_unb64(salt),int(rounds))
        return scheme=='pbkdf2_sha256' and hmac.compare_digest(_b64(actual),expected)
    except Exception: return False
def create_access_token(user_id: int):
    header=_b64(json.dumps({'alg':'HS256','typ':'JWT'},separators=(',',':')).encode())
    payload=_b64(json.dumps({'sub':str(user_id),'exp':int((datetime.now(timezone.utc)+timedelta(minutes=settings.jwt_access_token_expire_minutes)).timestamp())},separators=(',',':')).encode())
    unsigned=f'{header}.{payload}'; sig=_b64(hmac.new(settings.jwt_secret_key.encode(),unsigned.encode(),hashlib.sha256).digest())
    return f'{unsigned}.{sig}'
def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    err = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Invalid or expired credentials', headers={'WWW-Authenticate':'Bearer'})
    try:
        h,p,s=token.split('.'); unsigned=f'{h}.{p}'; expected=_b64(hmac.new(settings.jwt_secret_key.encode(),unsigned.encode(),hashlib.sha256).digest())
        if not hmac.compare_digest(s,expected): raise ValueError('signature')
        payload=json.loads(_unb64(p));
        if int(payload['exp']) < int(datetime.now(timezone.utc).timestamp()): raise ValueError('expired')
        uid=int(payload['sub'])
    except Exception: raise err
    user = db.get(User, uid)
    if not user: raise err
    return user
def admin_required(user: User = Depends(get_current_user)) -> User:
    if user.role != 'admin': raise HTTPException(403, 'Administrator access required')
    return user
