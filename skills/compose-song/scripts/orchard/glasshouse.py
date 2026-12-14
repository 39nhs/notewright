"""Glasshouse acoustic sketches. Generate the bank from equations and seeded noise.
Python 3.10+, numpy, scipy. Run: python glasshouse.py [destination] [--workers 4]
No audio input. No internet. Use a fresh destination for experiments.
"""
import os
os.environ['OPENBLAS_NUM_THREADS']='1'
from pathlib import Path
import argparse
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.signal import butter, sosfilt
from scipy.io import wavfile

SR=36000
TAU=2*np.pi
P='WillowPiano'
C='LindenCello'
def rms(a):
    return np.sqrt(np.mean(a*a))
def noise(r,t,lo,hi):
    a=sosfilt(butter(2,(lo,hi),'bandpass',fs=SR,output='sos'),r.normal(size=len(t)))
    return a/rms(a)
def dry_room(a):
    # early wood reflections only, leave the hall to the mix
    y=a.copy()
    for ms,g in [(3.7,.081),(7.3,-.084),(11.1,.061),(15.5,.059),(19.7,-.053),(24.8,.038),(32,.032)]:
        i=round(ms*SR*.001)
        y[i:]+=g*a[:-i]
    return y
def piano(k,d,r):
    f=440*2**((k-69)/12 + 0.00041*((k-62)/20)**3)
    t=np.arange(round(SR*np.interp(k,[21,57,76,100],[7.6,6.4,4.7,3.3])))/SR
    a=np.zeros_like(t)
    B=.000115+.000155*2**((k-65)/8)+.000108*2**((40-k)/10)
    unison=[(0,1)] if k<31 else [(-.65,.52),(.58,.48)] if k<44 else [(-1.22,.25),(0,.48),(1.48,.27)]
    unison=[(c*r.uniform(.83,1.21),w) for c,w in unison]
    tau=np.interp(k,[21,40,54,64,74,85,108],[2.45,1.59,1.12,.76,.52,.31,.17])
    notch=r.uniform(7.65,8.55)
    for h in range(1,84):
        fr=f*h*np.sqrt((1+B*h*h)/(1+B))
        if fr>10800:break
        # string stiffness, hammer position, loss of treble on a soft stroke
        env=(.09+abs(np.sin(h*np.pi/notch)))**1.19/h**(1.29-.23*d)
        env*=1/np.sqrt(1+(fr/(1120+1060*d))**3.5)
        env*=10**(np.interp(fr,[25,58,105,185,330,650,1230,2150,3000,6500,10800],
                            [-17,-.5,1,0,1,-1,-3,-3,0,-4,-10])/20)
        # Short, bright hammer excitation falls back into the main string
        # spectrum. Slightly different partial losses for each string length.
        env*=r.uniform(.79,1.23)
        env*=1+min(1,max(0,h-3)/2)*(.96-.49*max(0,min(1,(k-56)/10)))
        env*=10**(-np.clip((k-60)/12,0,1.26)*(1-.33*d)*min(1,h-1)*11/20)
        if env<.00042:continue
        life=(1.18 if k<55 else .91)*tau*r.uniform(.91,1.09)/(1+.036*(h-1)+.00018*(fr-f))
        x=t[:int(SR*life*10)]
        ph=TAU*fr*x
        y=np.zeros_like(x)
        for cents,w in unison:
            y+=w*np.sin(ph*(1+cents*.0005776)+r.normal(0,.23)+.51*h**1.72)
        decay=(.73*np.exp(-x/life)+.27*np.exp(-x/(life*2.38)))
        decay*=(1+(.18+.46*d)*min(1,(fr-f)/1600)*np.exp(-x*13))
        a[:len(x)]+=y*decay*env*np.sign(np.sin(h*np.pi/notch))
    a*=1-np.exp(-t/(.0064-.00295*d))
    a/=rms(a[:int(.08*SR)])
    # strike, action and a short soundboard response
    u=t[:SR//3]
    hit=.267*noise(r,u,120,680+300*d)*np.exp(-u*49)
    hit+=(.037+.057*d)*noise(r,u,980,4500)*np.exp(-u*102)
    for mode in [102,157,205,281,376,492,643]:
        hit+=r.uniform(.078,.14)*np.sin(TAU*mode*u+r.random()*TAU)*np.exp(-u*30)
    # sympathetic vibration of neighbouring strings and undamped treble
    # partials, excited strongest near coincident harmonics
    for h in range(1, min(24, int(5800/f)+1)):
        hz=h*f*np.sqrt((1+B*h*h)/(1+B))
        for ratio in (r.uniform(.976,.998),r.uniform(1.003,1.022)):
            hit+=np.sin(TAU*hz*ratio*u+r.uniform(0,TAU))*np.exp(-u*(16+.002*hz))*(.093/h**.69)
    a[:len(u)]+=hit*(1-np.exp(-u*1200))
    a=dry_room(a)
    return t,a*(.138+.017*d if k<55 else .104+.021*d)/rms(a[:int(.08*SR)])

def bow_voice(k,d,r,offset):
    t=np.arange(SR*8)/SR
    f=440*2**((k-69)/12)
    def drift(rate):
        grid=np.arange(0,t[-1]+1,1/rate)
        return np.interp(t,grid,r.normal(size=len(grid)))
    # slightly flat bow catch, delayed finger motion and correlated bow pressure
    onset=np.clip((t-r.uniform(.11,.2))/.28,0,1)
    pressure=.106*drift(2.9)+.019*drift(13)
    cycle=np.cumsum(r.uniform(5.03,5.5)+.22*drift(3.2))*TAU/SR
    vib=np.sin(cycle)+.09*np.sin(2*cycle+.4)
    cents=-r.uniform(6,14)*np.exp(-t*22)+1.55*drift(4.8)+.55*drift(47)
    cents+=onset*(11+6*d+1.6*drift(2.5))*vib
    cents+=offset+2*drift(1.95)
    phase=np.cumsum(f*TAU/SR*2**(cents/1200))
    a=np.zeros_like(t)
    pos=r.uniform(.104,.13)+.007*drift(2.3)
    # cello body response and bridge hill
    for n in range(1,88):
        fr=f*n
        if fr>8800:break
        gain=np.interp(fr,[65,110,173,205,257,308,386,465,565,705,832,1030,1300,1610,2240,2790,3550,5050,8800],
                         [-13,-5,2,-2,3,1,-3,1,-5,-1,-6,-3,-7,-11,-3,-6,-13,-20,-35])
        g=10**((gain+r.normal(0,3.3))/20)/n**(1.19-.13*d)
        if g<.0009: continue
        # partials brighten with pressure and respond differently to the moving finger
        strength=(.43+.74*np.abs(np.sin(TAU*.5*pos*n)))*(1+min(fr/1000,1)*pressure)
        strength*=1+.055*drift(8)+.08*onset*vib*r.uniform(-1,1)
        a+=g*strength*np.sin(phase*n+r.uniform(-2.3,2.3)+.08*drift(5))
    a/=rms(a)
    bow=noise(r,t,840,5100)
    a+=bow*(.013+.006*d+.14*np.exp(-t*16))+.009*noise(r,t,280,940)
    a*=np.interp(t,[0,.009,.037,.115,.25,.54,.98,1.5,2.3,8],[0,.038,.17,.46,.76,.92,1,.94,1,.94])
    a*=1+pressure+.033*np.sin(cycle+.8)*onset
    return t,a

def cello(k,d,r):
    t,a=bow_voice(k,d,r,0.)
    for offset,w in [(-4,.58),(4.8,.42)]:
        _,b=bow_voice(k,d,r,offset)
        a+=w*b*np.minimum(t*7,1)
    a=dry_room(a)
    return t,a*(.105+.015*d)/rms(a[SR:3*SR])

def make(job):
    dest,name,k,i,count=job
    r=np.random.default_rng(4314000+k*583+i+(name==P)*100000)
    t,a=(piano if name==P else cello)(k,i/(count-1),r)
    a*=np.sin(np.clip((t[-1]-t)/.37,0,1)*np.pi/2)**2
    a*=min(1,.95/np.max(np.abs(a)))
    out=dest/name/f'n{k:03d}_{i+1}.wav'
    pcm=np.rint(32767*a+r.random(len(t))-r.random(len(t))).astype('<i2')
    pcm[0]=pcm[-1]=0
    wavfile.write(out,SR,pcm)
    return out.name

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('dest',type=Path,nargs='?',default=Path('bank'))
    cli.add_argument('--workers',type=int,default=4)
    cli.add_argument('--only',choices=[P,C])
    opts=cli.parse_args()
    dest=opts.dest
    jobs=[]
    maps={}
    for name,lo,hi,step,vel,release in [(P,21,108,3,[0,68,93,127],.41),(C,36,81,2,[0,72,127],.28)]:
        if opts.only and name!=opts.only:continue
        (dest/name).mkdir(parents=True,exist_ok=True)
        lines=[f'<global> ampeg_attack=0.001 ampeg_release={release}']
        for l in range(lo,hi+1,step):
            h=min(hi,l+step-1)
            k=(l+h)//2
            for i,(low,high) in enumerate(zip(vel,vel[1:])):
                jobs.append((dest,name,k,i,len(vel)-1))
                lines.append(f'<region> lokey={l} hikey={h} pitch_keycenter={k} lovel={low+1} hivel={high} sample={name}/n{k:03d}_{i+1}.wav')
        maps[name]=lines
    with ProcessPoolExecutor(opts.workers) as pool:
        for i,file in enumerate(pool.map(make,jobs)):
            if i%15==0:print(i+1,file,flush=True)
    for name,lines in maps.items():
        (dest/(name+'.sfz')).write_text('\n'.join(lines)+'\n',encoding='ascii')
    print(len(jobs),'samples written to',dest)
if __name__=='__main__':
    main()
