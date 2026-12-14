"""python build.py bank [--start 1 --end 65 --workers 5]. Requires numpy and scipy."""
from models import *
from more import extra
voices=voices+extra
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from scipy.io import wavfile
import argparse
def make(job):
    i,key,layer,output=job
    r=np.random.default_rng(76000000+10000*i+10*key+layer)
    v=.22+.66*layer
    if i>=60:
        from percussion import drum
        y=drum(i-60,key,r)
    else:
        t=np.arange(round(voices[i][6]*SR))/SR
        f=440*2**((key-69)/12)
        if i<10:y=pluck(i,t,f,v,r)
        elif i<16:y=strike(i,t,f,v,r)
        elif i>=36:
            from more import model
            y=model(i,t,f,v,r)
        else:
            from sustained import voice
            y=voice(i,t,f,v,r)
    # target RMS in the most energetic 85ms, keeping native transients
    rate=48000 if i>=60 else SR
    w=rate//12
    a=np.max(np.mean(y[:len(y)//w*w].reshape(-1,w)**2,axis=1))**.5
    target=(.139 if i<16 or i==34 else .114)*(.93+.15*v) if i<60 else (.22 if key in [36,38,41,45,48] else .125 if key in (37,39,40,80,85) else .048 if key in (61,62,69,70,72,74,58) else .078 if key in (42,44,60,63,64,67,78,79,88) else .091)
    y*=min(.925/np.max(abs(y)),target/a)
    n=min(len(y)//6,round(rate*(.035 if i>=60 else .32)))
    y[-n:]*=np.cos(np.linspace(0,pi*.5,n))**2
    if not np.all(np.isfinite(y)) or rms(y)<.001: raise RuntimeError(output)
    out=np.rint(32767*y+r.random(len(y))-r.random(len(y))).astype('<i2')
    out[0]=out[-1]=0
    wavfile.write(output,rate,out)
    return i
def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('dest',type=Path,nargs='?',default=Path('bank'))
    cli.add_argument('--start',type=int,default=1)
    cli.add_argument('--end',type=int,default=65)
    cli.add_argument('--workers',type=int,default=5)
    args=cli.parse_args()
    jobs=[]
    maps={}
    for i in range(args.start-1,args.end):
        if i<60:
            slug,_,_,lo,hi,gm,duration,rel=voices[i]
            groups=[(k,min(k+2,hi)) for k in range(lo,hi+1,3)]
        else:
            from percussion import kits,kitmap
            slug=kits[i-60][0]
            groups=[(k,k) for k in kitmap(i-60)]
        lines=['<global> ampeg_attack=0.001 ampeg_release='+str(rel) if i<60 else '<global> ampeg_attack=0.001 loop_mode=one_shot']
        (args.dest/slug).mkdir(exist_ok=True,parents=True)
        for l,h in groups:
            k=(l+h)//2
            for j,(a,b) in enumerate([(1,79),(80,127)] if i<60 else [(1,127)]):
                name=f'{slug}/k{k:03d}v{j+1}.wav'
                jobs.append((i,k,j,args.dest/name))
                lines.append(f'<region> lokey={l} hikey={h} pitch_keycenter={k} lovel={a} hivel={b} sample={name}')
        maps[i]=(args.dest/(slug+'.sfz'),'\n'.join(lines)+'\n')
    print(len(jobs),'samples',flush=True)
    with ProcessPoolExecutor(args.workers) as pool:
        for n,i in enumerate(pool.map(make,jobs)):
            if n+1==len(jobs) or jobs[n+1][0]!=i:
                p,text=maps[i]
                p.write_text(text,encoding='ascii')
                print(n+1,p.stem,flush=True)
if __name__=='__main__':main()
