"""Band-limited moving wavetables, acoustic reed/pipe spectra, bow groups, synths."""
from models import *
def table(phi,amps,phases):
    spec=np.zeros(2049,complex)
    spec[1:len(amps)+1]=amps*np.exp(1j*phases)
    a=np.fft.irfft(spec)
    a=a/(rms(a)+1e-10)
    return np.interp((phi%1)*4096,np.arange(4097),np.r_[a,a[0]])
def voice(i,t,f,v,r):
    # slow, correlated gesture plus independent pitch drifts for ensemble sounds
    n=np.arange(1,min(68,int(11300/f))+1)
    hz=f*n
    a=np.ones_like(hz)
    ph=r.uniform(0,tau,len(n))
    offset=[0]
    noise=0
    attack=.041
    vibr=6
    breath=.05
    def peaks(*pairs):return np.interp(hz,*zip(*pairs))
    if i==16:
        a=n**(-2.3+.45*v)*exp(-hz/4900)
        vibr,attack,noise=13,.073,.049
    if i==17:
        a=np.where(n%2,1,.075+.22*v)*n**(-1.08+.23*v)*exp(-hz/3500)
        vibr,noise=3,.021
    if i==18:
        a=n**(-.83+.25*v)*peaks((120,.31),(710,.65),(1280,1.83),(1900,.56),(2850,.67),(4150,.14),(8700,.02))
        vibr,noise=12,.025
    if i==19:
        a=n**(-1.12+.24*v)*peaks((100,.37),(375,.81),(640,1.62),(1080,.82),(2150,.68),(4100,.095),(7300,.04))
        vibr,noise,attack=16,.047,.07
    if i in (20,21):
        a=n**(-.98+.6*v)*exp(-(hz/((840 if i==20 else 1230)*(1+v)))**1.75)
        a[0]*=.73
        vibr,attack,noise=(4,.115,.012) if i==20 else (11,.059,.018)
    if i==22:
        a=n**(-2.1+.45*v)*peaks((100,.85),(680,1),(1250,1.7),(2050,.51),(5200,.21))
        vibr,attack,noise=19,.085,.111
    if i in (23,24,25):
        a=n**(-1.11+.16*v)*peaks((60,.31),(190,1),(355,1.2),(496,.65),(701,1.24),(1100,.83),(1470,.46),(2380,.89),(3600,.28),(6910,.045))
        vibr,attack,noise=(14,.089,.025) if i==23 else (10,.162,.018)
        if i!=23:offset=[-6,-3,0,4,7]
        if i==25:vibr,attack,noise=2,.017,.054
    if i==26:
        a=n**(-1.17)*peaks((105,.15),(395,.52),(714,1.65),(935,.49),(1210,1.05),(1560,.09),(2510,.24),(3850,.01))
        offset=[-9,-5,0,3,8]
        vibr,attack,noise,breath=11,.246,.028,.14
    if i==27:
        a=n**(-1.02+.21*v)*exp(-hz/3400)
        offset=[-3,0,11]
        vibr,attack,noise=2,.042,.009
    if i==28:
        a=np.zeros_like(hz)
        z=[1,.74,.52,.51,.018,.12,.013,.076]
        a[:min(8,len(n))]=z[:len(n)]
        vibr,attack,noise=2.1,.009,.002
    if i==29:
        a=1./n**(3.2-v)
        vibr,attack,breath=0,.009,0
    if i==30:
        a=1./n**1.09*exp(-hz/1400)
        offset=[-14,0,14]
        vibr,attack,breath=0,.017,.018
    if i==31:
        a=1./n**1.37*exp(-hz/2010)
        offset=[-9,-4,0,5,11]
        vibr,attack,breath=4,.29,.15
    if i==32:
        a=np.sin(pi*n*.33)/n**1.16*exp(-hz/4600)
        ph=n*0.
        vibr,attack,breath=5,.007,0
    if i==33:
        a=n**(-1.28+.17*v)*exp(-hz/3550)
        offset=[-5,0,5]
        vibr,attack,breath=10,.024,.02
    if i==34:
        a=n**-1.36*exp(-hz/3800)
        vibr,attack,breath=0,.004,0
    if i==35:
        a=n**-1.85*exp(-hz/2600)
        offset=[-4,3]
        vibr,attack,noise=7,.031,.009
    a*=np.where(n>1,.75+.43*v,1.)
    y=np.zeros_like(t)
    for off in offset:
        angle=tau*r.uniform(4.87,5.75)*t+1.12*sin(t*3+r.uniform(0,tau))
        cents=off+vibr*(sin(angle)*np.clip((t-.115)*3,0,1)+.132*drift(t,r,6))
        if i<=27:cents-=r.uniform(3,17)*exp(-t*33)
        if i==22:cents-=33*exp(-t*13)
        if i==35:cents+=12*sin(tau*.56*t)
        if i==34:cents+=145*exp(-t*102)
        phi=np.cumsum(f/SR*2**(cents/1200))+r.random()
        amp=a*(1+.14*r.uniform(-1,1,len(n)))
        w=table(phi,amp,ph+r.uniform(-.25,.25,len(n)))
        y+=w*(1+breath*drift(t,r,4.1)+min(vibr*.004,.052)*sin(angle+.66))
    y/=rms(y)
    if i in (19,20,21,26,30,31,34,35):
        control=(1-exp(-t*15)) if i in (19,20,21,26) else (.56+.39*sin(tau*.57*t)) if i in (30,31) else exp(-t*9)
        y=y*(.26+.74*control)+sosfilt(butter(2,min(f*1.83,7000),fs=SR,output='sos'),y)*.68*(1-control)
    if i==30:y=np.tanh(y*.94)+.6*sin(tau*f*t)
    if i==28:y*=.96+.04*sin(tau*5.64*t)
    if noise:
        y+=air(t,r,660 if i!=22 else 320,6100 if i!=22 else 3400)*noise*(.78+2.73*exp(-t*23)+.08*drift(t,r,16))
    if i==25:y*=exp(-t*8.75)
    if i==34:y*=exp(-t*4.16)
    if i==35:y*=exp(-t*.81)
    if i==28:y+=.082*air(t,r,1800,6600)*exp(-t*103)
    return y*(1-exp(-t*2.16/attack))
