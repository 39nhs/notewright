"""Orchard 1.0. Deterministic models only. No input recordings.
Tuple fields: slug, Korean label, useful role, lowest & highest MIDI,
GM fallback (0-based), sample seconds, key release seconds.
"""
import os
os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np
from scipy.signal import butter, sosfilt
SR=32000
pi=np.pi
tau=2*pi
sin=np.sin
exp=np.exp
voices=[
('nylon-guitar','나일론 기타','부드러운 독주와 보사노바 코드',40,84,24,4.3,.19),
('steel-guitar','스틸 현 어쿠스틱 기타','밝은 스트럼과 포크 반주',40,84,25,5,.22),
('clean-guitar','클린 일렉 기타','팝의 여백을 채우는 분산 화음',40,87,27,5,.17),
('mute-guitar','팜 뮤트 기타','짧게 끊는 펑크 싱코페이션',40,79,28,1.3,.065),
('drive-guitar','크런치 기타','록 리프와 두 음 파워 코드',38,85,29,4.7,.13),
('upright-bass','콘트라베이스 피치카토','재즈의 걷는 저음과 어쿠스틱 편성',28,64,32,3.9,.21),
('finger-bass','핑거 베이스','둥글게 이어지는 밴드 저음',28,67,33,4.6,.125),
('pick-bass','피크 베이스','록과 빠른 8분음표',28,67,34,3.4,.095),
('clavinet','클라비넷','짧은 펑크 코드와 리듬 리프',36,84,7,2.3,.085),
('koto','고토','현을 뜯는 장식음과 동양풍 선율',43,87,107,4.7,.35),
('tine-ep','틴 일렉 피아노','잔잔한 재즈 보이싱과 네오 소울',28,96,4,5.6,.38),
('reed-ep','리드 일렉 피아노','중음이 도드라지는 레트로 팝',33,93,5,4.9,.28),
('marimba','마림바','나무 타격음과 짧은 저음 대선율',36,96,12,2.5,.25),
('vibraphone','비브라폰','느린 트레몰로와 재즈 선율',53,89,11,5.7,.48),
('kalimba','칼림바','작은 오르골 느낌의 단선율',48,87,108,2.7,.24),
('celesta','첼레스타','현 위에 살짝 얹는 고음 장식',48,99,8,3.7,.34),
('air-flute','플루트','가벼운 고음 선율과 목관 이중주',60,96,73,6.3,.16),
('reed-clarinet','클라리넷','차분한 중저음 주제와 응답',50,92,71,6.3,.15),
('oboe','오보에','현 사이를 뚫고 나오는 애수 어린 독주',58,88,68,6.1,.15),
('alto-sax','알토 색소폰','재즈 발라드와 짧은 응답',49,81,65,6.2,.16),
('round-horn','프렌치 호른','넓은 화성과 중저음 크레셴도',35,76,60,6.7,.25),
('flugelhorn','플뤼겔호른','둥근 금관 솔로와 팝 브라스',52,84,56,6.2,.17),
('bamboo-flute','대나무 피리','숨이 섞인 서정적인 긴 음',50,86,77,6,.22),
('solo-viola','비올라','중음역을 노래하는 단선율',48,87,41,6.6,.22),
('chamber-strings','실내 현악 합주','길게 받쳐 주는 화성과 후렴 확장',36,93,48,7.4,.34),
('short-strings','짧은 현악 합주','스타카토 응답과 리듬 악센트',36,93,45,1.1,.108),
('air-choir','모음 합창','느린 배경 화음과 클라이맥스',43,84,52,7.6,.55),
('musette','아코디언','왈츠 반주와 민속풍 멜로디',45,87,21,6.5,.135),
('drawbar-organ','드로바 오르간','소울 반주와 지속 화음',36,93,16,6.6,.066),
('sub-bass','서브 베이스','전자음악 킥 아래의 단음 저역',24,54,38,5.5,.12),
('reese-bass','리드미컬한 리스 베이스','브레이크비트의 움직이는 저음',24,59,39,5.5,.115),
('cloud-pad','소프트 패드','저밀도 배경과 구간 연결',36,90,89,7.8,.72),
('pulse-lead','펄스 리드','칩튠과 짧은 훅',48,93,80,5.5,.095),
('silk-lead','소프트 톱니파 리드','게임 음악 후렴의 긴 주선율',48,93,81,5.8,.15),
('bubble-pluck','버블 플럭','경쾌한 전자음과 짧은 코드',45,96,98,2,.18),
('tape-keys','테이프 키보드','느슨하게 흔들리는 로파이 반주',36,90,90,5.3,.29)]
def rms(x):return np.sqrt(np.mean(x*x)+1e-16)
def band(x,lo,hi):return sosfilt(butter(2,[lo,hi],'band',fs=SR,output='sos'),x)
def env(t,*points):return np.interp(t,*zip(*points))
def drift(t,r,hz):
    g=np.arange(0,t[-1]+1,1/hz)
    return np.interp(t,g,r.standard_normal(len(g)))
def air(t,r,lo,hi):
    y=band(r.standard_normal(len(t)),lo,hi)
    return y/rms(y)
def pluck(i,t,f,v,r):
    # pick point, pickup point, spectral slope, decay, string stiffness, pick noise
    pos,pick,slope,life,B,hit=[
    (.24,.00,1.39,.91,.000041,.053),(.145,0,1.12,1.26,.00008,.095),
    (.19,.31,1.06,1.41,.000035,.032),(.16,.34,.89,.136,.00002,.09),
    (.13,.23,.98,1.84,.000052,.04),(.27,0,1.17,.81,.00025,.085),
    (.22,.32,1.04,1.32,.00008,.04),(.14,.25,.96,.87,.00013,.089),
    (.085,.23,.83,.47,.000015,.036),(.114,0,.8,1.22,.00029,.108)][i]
    life*=np.clip((190/f)**.32,.51,1.45)
    pos*=r.uniform(.93,1.07)
    y=np.zeros_like(t)
    for h in range(1,42):
        hz=f*h*np.sqrt((1+B*h*h)/(1+B))
        if hz>10000:break
        weight=sin(pi*h*pos)/h**(slope-.19*v)
        if pick:weight*=sin(pi*h*pick)
        if i==5:weight*=np.interp(hz,[40,90,162,260,800],[.46,1,1.31,.79,.65])
        if i in (0,1,9):weight*=np.interp(hz,[75,104,158,211,310,510,850,2500],[.55,1.4,.8,1.28,.8,1.14,.8,.65])
        decay=life/(1+(.075 if i!=9 else .042)*(h-1)+.00012*(hz-f))
        if i<5:
            decay*=r.uniform(.83,1.12)/(1+.09*(h-1))
            weight*=r.uniform(.78,1.16)
            if i==2: weight/=1+(hz/3100)**2
        x=t[:int(SR*decay*7)]
        ph=tau*hz*(x-(.00017 if i!=9 else .00088)*exp(-x*19))+r.uniform(-.23,.23)
        if i<5:
            ph+=r.uniform(-.65,.65)+.002*hz*(1-exp(-x*38))
            a=.82*sin(ph)+.24*sin(ph*(1+r.uniform(-.0014,.0014))+.48)
            if i==1 and h<=9:a+=.13*sin(ph*1.0024)
            y[:len(x)]+=weight*a*exp(-x/decay)
        else:y[:len(x)]+=weight*sin(ph)*exp(-x/decay)
    y/=rms(y[:int(SR*.08)])
    if i==4:
        cab=band(y,100,5180)
        y=band(np.tanh(cab*(1.75+1.71*v)+.166)-.165,86,3860)
        y+=.14*band(y,920,1860)
    if i in (2,6,7,8):y=np.tanh(y*(.46+v*.23))
    u=t[:SR//3]
    y[:len(u)]+=hit*(.8+.65*v)*air(u,r,460 if i in (5,6,7) else 1320,6700)*exp(-u*59)
    if i<5:
        y[:len(u)]+=(.084+.102*v)*air(u,r,720,4680)*exp(-u*93)
        y[:len(u)]+=.115*air(u,r,130,941)*exp(-u*31)
        y*=1+.02*sin(t*26)
    if i in (0,1,5,9):
        for hz in ([83,141,215,265,350] if i==5 else [103,202,271,410,590]):
            y[:len(u)]+=(.215 if i<2 else .127)*sin(tau*hz*u+r.uniform(0,tau))*exp(-u*30)
    return y*(1-exp(-t*(230 if i==5 else 790)))
def strike(i,t,f,v,r):
    # free-decaying modes of reeds, tuned bars and tines
    modes=[
    [(1,1,1.66),(2.002,.16,.71),(3.01,.072,.34),(6.81,.061,.153),(12.7,.036,.074)],
    [(1,1,1.26),(2,.39,.78),(3,.135,.34),(4,.08,.25),(5.94,.063,.13)],
    [(1,1,.42),(4,.43,.125),(10.04,.21,.072),(17.9,.095,.039)],
    [(1,1,1.96),(3.99,.26,.41),(9.83,.095,.19),(15.2,.05,.068)],
    [(1,1,.72),(2.013,.13,.43),(5.93,.32,.117),(10.27,.24,.045)],
    [(1,1,1.04),(2.006,.154,.68),(4.8,.23,.179),(8.24,.12,.104),(12.36,.043,.04)]][i-10]
    y=np.zeros_like(t)
    for h,w,d in modes:
        if f*h>11200:continue
        life=d*np.clip((330/f)**.31,.52,1.46)
        x=t[:int(SR*life*8)]
        y[:len(x)]+=w*(1 if h==1 else .56+.85*v)*sin(tau*f*h*x)*exp(-x/life)
    if i in (10,11):
        y=np.tanh(y*(.84+v*.73))*(1+(.06 if i==10 else .12)*sin(tau*4.53*t))
    if i==13:y*=.9+.1*sin(tau*4.06*t)
    u=t[:SR//5]
    y[:len(u)]+=(.05+.06*v)*air(u,r,660,4200)*exp(-u*95)
    return y*(1-exp(-t*(390 if i in (10,11) else 1400)))
