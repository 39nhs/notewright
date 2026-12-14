"""48 kHz percussion. Each cymbal has a stable modal fingerprint.
Stick position and phase vary between strikes. No samples required."""
from models import *
from scipy.signal import lfilter
RATE=48000
kits=[('studio-kit','스튜디오 드럼','밴드 팝과 록'),('break-kit','브레이크 드럼','빠른 정글과 브레이크비트'),('night-kit','나이트 드럼','재즈와 느린 그루브')]
keys={35:'low kick',36:'kick',37:'cross stick',38:'snare',39:'clap',40:'snare B',41:'floor tom',42:'closed hat A',43:'low tom',44:'pedal hat',45:'mid tom',46:'open hat',47:'mid-high tom',48:'high tom',49:'crash A',50:'small tom',51:'ride bow A',52:'china',53:'ride bell A',54:'tambourine',55:'splash',56:'cowbell',57:'crash B',58:'snare ghost',59:'ride edge',60:'closed hat B',61:'closed hat soft A',62:'closed hat soft B',63:'half-open hat A',64:'half-open hat B',65:'hat accent',66:'hat foot splash',67:'open hat short',68:'ride bow B',69:'ride bow soft A',70:'ride bow soft B',71:'ride bell B',72:'ride bell soft',73:'ride wash',74:'crash soft',75:'crash choke',76:'crash dark',77:'ride choke',78:'shaker A',79:'shaker B',80:'rimshot',81:'reverse crash',82:'open hat B',83:'crash short',84:'ride tip',85:'snare drag',86:'kick soft',87:'side stick',88:'brush swish'}
metals=[42,44,46,49,51,52,53,55,57,59,*range(60,78),81,82,83,84]
def hiss(t,r,lo,hi):
    a=sosfilt(butter(3,(lo,hi),'band',fs=RATE,output='sos'),r.standard_normal(len(t)))
    return a/rms(a)
def plate(style,k,r):
    hat=k in (42,44,46,60,61,62,63,64,65,66,67,82)
    ride=k in (51,53,59,68,69,70,71,72,73,77,84)
    bell=k in (53,71,72)
    soft=k in (61,62,69,70,72,74)
    tip=ride and k not in (59,73)
    dur={42:.31,60:.31,61:.22,62:.22,44:.24,46:1.49,82:1.49,63:.64,64:.64,65:.42,66:.86,67:.51,49:4.56,57:4.32,55:1.91,52:3.15,74:3.42,75:.79,76:5.,77:.85,81:2.73,83:1.43}.get(k,5.25 if not tip else 4.1)
    scale=[1,.72,1.1][style]
    if k in (75,77):scale=1.
    t=np.arange(round(RATE*dur*scale))/RATE
    plateid=1 if hat else 2 if ride else {55:5,52:6,76:7}.get(k,3)
    p=np.random.default_rng(39004+style*127+plateid)
    pitch=[1.02,1.13,.84][style]*{55:1.4,52:.89,76:.78}.get(k,1)
    # A sparse group of low plate resonances, then a dense, noisy band of high modes.
    base=535 if hat else 228 if ride else 318
    freqs=(base+np.geomspace(130,16100,235)*p.uniform(.91,1.1,235))*pitch
    # mode summation by inverse FFT, retaining phase between envelope changes
    def cluster(lo,hi,index):
        n=len(t)
        hz=freqs[(freqs>=lo)&(freqs<hi)]
        indices=np.rint(hz*n/RATE).astype(int)
        bins=np.zeros(n//2+1,complex)
        np.add.at(bins,indices,r.uniform(.28,1,len(hz))*np.exp(1j*r.uniform(0,tau,len(hz))))
        x=np.fft.irfft(bins,n=n)
        return x/(rms(x)+1e-6)
    life=dur*scale/5.67
    if k in (75,77):life=.73
    if k in (42,44,60,61,62,65):life*=.80
    y=np.zeros_like(t)
    colour=([.027,.118,.55,.96,.79] if hat else [.135,.36,.66,.61,.43] if ride else [.124,.33,.71,.73,.51])
    if k==52:colour=[.34,.81,.77,.49,.27]
    if k==55:colour=[.08,.31,.63,.91,.61]
    if k==76:colour=[.32,.65,.71,.47,.23]
    for j,(lo,hi) in enumerate([(240,1150),(1050,3060),(2750,6200),(5500,10800),(9500,18600)]):
        tone=cluster(lo,hi,j)
        # dense adjacent resonances, not a smooth white spectrum
        spec=np.fft.rfft(hiss(t,r,lo,hi))
        axis=np.fft.rfftfreq(len(t),1/RATE)
        knots=np.arange(0,RATE//2+140,41+14*j)
        shape=np.interp(axis,knots,p.random(len(knots))**4)
        wash=np.fft.irfft(spec*(.048+shape),n=len(t))
        wash/=rms(wash)
        modal=(.62 if tip else .49 if hat else .395)*[1.45,1.14,.91,.72,.59][j]
        e=exp(-t/(life*[1.13,1,.89,.68,.49][j]))
        if not hat and not tip:
            e*=.66+.94*(1-exp(-t*(23+4*j)))
        if hat and k in (46,82,63,64,67,66):e*=1+.14*sin(123*t)*exp(-t*6)
        g=colour[j]*(1+(.07 if style==1 else -.155 if style==2 else 0)*(j-1))
        if soft:g*=1-j*.115
        y+=g*e*(modal*tone*(.82+.18*sin(tau*(3.3+j)*t))+wash*(.74-.34*modal))
    if ride:
        # bell is made of inharmonic, pitched modes. Bow has a subtler ping.
        z=np.zeros_like(t)
        for j,fr in enumerate([447,873,1231,1670,2369,3481,4120,5083]):
            w=([.028,.11,.29,.37,.28,.38,.21,.18] if bell else [.024,.058,.079,.085,.076,.081,.102,.091])[j]
            z+=w*r.uniform(.85,1.14)*sin(tau*fr*pitch*t)*exp(-t/(life*(.78-j*.056)))
        y=y*(.39 if bell else .52 if tip else .89)+z*(1 if tip else .46)
    if tip or hat:
        # wooden tip excitation and very short, sharp metal tick
        head=np.zeros_like(t[:RATE//4])
        u=t[:len(head)]
        tones=([2020,2875,3520,4715,5690,7820,9940] if not hat else [3030,5790,6560,7710,8940,11100])
        for j,hz in enumerate(tones):
            fr=hz*pitch*(.77 if bell else 1.)
            head+=sin(tau*fr*r.uniform(.995,1.005)*u+r.uniform(0,tau))*exp(-u*(24+5*j if not hat else 70+10*j))
        y[:len(u)]+=head*(.41 if tip else .245)
    if ride and tip:
        y*=.45+.55*exp(-t*14)
        y+=.69*hiss(t,r,540,2100)*exp(-t*183)
    if hat:
        y*=.65+.35*exp(-t*62)
        if k in (42,60,61,62,44,65):y*=.61+.49*exp(-t*82)
    if k==52:y*=1+.22*sin(tau*(28*t+3*sin(6*t)))
    strike=(2.5 if tip else 1.05 if hat else .51)*(.83 if soft else 1)
    if k==73:strike=.26
    y+=strike*(.63*hiss(t,r,1760,5900)+.58*hiss(t,r,5700,14400))*exp(-t*(238 if tip else 244))
    if k in (44,66):y+=.55*hiss(t,r,410,1320)*exp(-t*91)
    if k in (75,77):y*=exp(-np.maximum(t-.36,0)*36)
    if k==83:y*=exp(-np.maximum(t-.68,0)*6)
    if k==81:y=y[::-1].copy()
    return y*(1-exp(-t*3300))
kits.extend([('world-kit','어쿠스틱 타악기','손 타악기와 민속 악기, 종과 차임'),('circuit-kit','전자 드럼','클럽과 전자음악, 효과음')])
def kitmap(style):
    from extras import world,electro
    return keys if style<3 else world if style==3 else electro
def drum(style,k,r):
    if style>=3:
        from extras import special
        return special(style,k,r)
    if k in metals:return plate(style,k,r)
    short=style==1
    t=np.arange(round(RATE*(1.46 if k in [35,36,41,43,45,47,48,50,86] else .96)))/RATE
    def b(lo,hi):return hiss(t,r,lo,hi)
    def tone(f,d,drop=0,fall=.02):
        return sin(tau*(f*t+drop*fall*(1-exp(-t/fall))))*exp(-t/d)
    if k in (35,36,86):
        f=[54,61,49][style]*(.86 if k==35 else 1)
        y=tone(f,.138 if short else .197,128,.019)+.31*tone(f*1.97,.078,83,.026)
        y+=b(1150,5600)*exp(-t*218)*(.14 if k==86 else .47)
        y=np.tanh(y*(1.66 if short else 1.13))
    elif k in [38,40,58,80,85]:
        f=[194,227,172][style]*(1.075 if k==40 else 1)
        d=.061 if short else .091
        y=.73*tone(f,d,131,.013)+.45*tone(f*1.61,d*.73,42)+.16*tone(f*2.29,.097)
        y+=b(780,11700)*exp(-t/(d*1.17))*(.44 if k==58 else .71)+.36*b(350,2800)*exp(-t*33)
        if k==80:y+=tone(843,.043)+.72*tone(1443,.019)
        if k==85:y=.51*y+.7*np.roll(y,3100)+np.roll(y,5650)
    elif k in [41,43,45,47,48,50]:
        f={41:85,43:100,45:126,47:145,48:167,50:196}[k]
        y=tone(f,.181,39,.048)+.38*tone(1.57*f,.112,62,.025)+.27*b(580,6300)*exp(-t*92)
    elif k in [37,56,87]:
        f={37:571,56:812,87:437}[k]
        y=tone(f,.12 if k==56 else .028)+.84*tone(1.49*f,.061)+.43*tone(2.71*f,.024)+b(920,4800)*exp(-t*174)
    elif k==39:
        y=b(740,3580)*sum(exp(-np.maximum(t-z,0)*234)*(t>z) for z in [0,.009,.019,.031])+.33*b(980,8400)*exp(-t*14)
    elif k==54:
        y=(plate(style,63,r)[:int(.45*RATE)]+.45*tone(640,.059)[:int(.45*RATE)])
        y=y+.73*np.roll(y,930)
    elif k==88:y=b(540,8200)*np.exp(-((t-.24)/.143)**2)
    else:y=b(4100,15100)*(1-exp(-t*100))*exp(-t*(34 if k==78 else 24))
    return y*(1-exp(-t[:len(y)]*2200))
