"""Small percussion and electronic kit."""
from percussion import RATE,hiss
from models import *
world={35:'low frame drum',36:'bass drum',37:'claves',38:'cajon slap',39:'hand clap',40:'cajon bass',41:'djembe bass',42:'seed shaker',43:'djembe open',44:'djembe slap',45:'tabla low',46:'tabla high',47:'tabla bend',48:'taiko rim',49:'taiko center',50:'taiko edge',51:'finger cymbals',52:'gong',53:'small gong',54:'tambourine',55:'tambourine roll',56:'cowbell',57:'agogo pair',58:'low rattle',59:'handpan',60:'bongo high',61:'bongo low',62:'conga mute',63:'conga high',64:'conga low',65:'timbale high',66:'timbale low',67:'agogo high',68:'agogo low',69:'cabasa',70:'maracas',71:'short whistle',72:'long whistle',73:'guiro short',74:'guiro long',75:'wood clave',76:'woodblock high',77:'woodblock low',78:'cuica mute',79:'cuica open',80:'triangle mute',81:'triangle open',82:'shaker',83:'sleigh bells',84:'wind chimes'}
electro={35:'808 long kick',36:'club kick',37:'digital rim',38:'clipped snare',39:'machine clap',40:'double snare',41:'sub tom',42:'tight hat A',43:'analog tom',44:'foot hat',45:'mid tom',46:'open hat',47:'laser tom',48:'high tom',49:'filtered crash',50:'zap',51:'digital ride',52:'reverse hat',53:'metal bell',54:'bit tick',55:'burst cymbal',56:'analog cowbell',57:'short noise crash',58:'ghost snare',59:'ride edge',60:'tight hat B',61:'hat ghost A',62:'hat ghost B',63:'half hat',64:'stutter hat',65:'8-bit kick',66:'8-bit snare',67:'8-bit hat',68:'ride variation',69:'ride soft',70:'electro shaker',71:'clave',72:'click',73:'water pop',74:'coin',75:'choke crash',76:'noise lift 1s',77:'noise fall 1s',78:'vinyl stop',79:'snap',80:'bass drop',81:'reverse crash',82:'air lift 2s',83:'impact',84:'glitch fill'}
def special(index,k,r):
    t=np.arange(RATE*4)/RATE
    def osc(f,d,slide=0,rate=17,ph=0):
        return sin(tau*(t*f+slide/rate*(1-exp(-rate*t)))+ph)*exp(-t/d)
    def b(l,h,d):
        n=int(min(len(t),RATE*d*12))
        return np.pad(hiss(t[:n],r,l,h)*exp(-t[:n]/d),(0,len(t)-n))
    dur=.92
    if index==3:
        if k in (35,36,38,40,41,43,44,45,46,47,49,50,60,61,62,63,64,65,66):
            f={35:91,36:62,38:274,40:112,41:108,43:211,44:331,45:133,46:334,47:179,49:74,50:126,60:439,61:318,62:326,63:271,64:215,65:289,66:192}[k]
            d=.312 if k in (36,49,50) else .043 if k in (38,44,62) else .165 if k in (35,45,46,47,65,66) else .091
            dur=min(3,d*10)
            y=osc(f,d,-66 if k==47 else f*.187,12 if k==47 else 49)
            for h,g in zip([1.59,2.14,2.32,2.8,3.16,4.18],[.62,.48,.31,.25,.18,.094]):
                y+=g*osc(f*h,d*1.4/h,f*h*.11,51,r.random())
            y+=b(800,6100,.057 if k==38 else .011)*(1.2 if k in (44,38,62) else .38)
            if k in (49,50):y+=b(90,780,.12)*.44
            if k in (65,66):y+=osc(983,.19)*.39
        elif k in (37,48,75,76,77):
            f={37:1793,48:702,75:1361,76:1033,77:774}[k]
            y=osc(f,.032)+.44*osc(f*1.528,.024)+.34*b(1600,7450,.008)
        elif k in (39,42,54,55,58,69,70,82):
            dur={39:.43,42:.23,54:.47,55:1.85,58:.48,69:.36,70:.28,82:.21}[k]
            y=b(3380 if k!=39 else 620,14600 if k!=39 else 3800,dur/5)
            if k==39:y=sum(np.roll(y,j)*exp(-np.maximum(t-j/RATE,0)*42) for j in [0,368,673,1311])
            elif k in (54,55):
                y+=sum(.17*osc(f,dur/5) for f in r.uniform(4080,10320,27))
                if k==55:y*=(.82+.46*sin(tau*t*14))*exp(2.8*t/dur)
            else:y*=(1-exp(-t*(130 if k==82 else 66)))*(1+.28*sin(tau*t*(55 if k==69 else 32)))
        elif k in (71,72,78,79):
            f={71:2110,72:1740,78:710,79:433}[k]
            dur=.18 if k in (71,78) else .44
            y=osc(f,dur,.32*f,6)+.29*osc(2*f,dur,.64*f,6)
            y*=np.maximum(0,1-(t/dur)**2)
        elif k in (73,74):
            dur=.29 if k==73 else .79
            y=(b(820,6800,dur)+osc(1189,dur))*np.maximum(sin(tau*(63*t-26*t*t)),0)**8
        elif k==84:
            dur=3.5
            y=sum(np.roll(osc(1040*2**(i/12),.43),int(RATE*(.068*i+r.random()*.035))) for i in [0,2,4,7,9,12,14,16,19,21,24])
        else:
            f={51:2140,52:102,53:312,56:613,57:751,59:294,67:971,68:647,80:1706,81:1706,83:2601}[k]
            d=.045 if k==80 else .76 if k in (52,53,81) else .36 if k in (59,51) else .153
            dur=min(4,d*10)
            rat=[1,2.005,3.01,4.172] if k==59 else [1,1.493,2.107,2.732,3.46,4.264,5.41,7.05,8.17]
            y=sum(osc(f*h,d/h**.4,(-.075 if k in (52,53) else 0)*f*h,6)/h**.47 for h in rat if f*h<17200)
            if k in (52,53):y=y*(1-exp(-t*14))+.22*b(190,2610,.32)
            if k==83:y+=1.4*b(5100,17700,.149)
            if k==57:y+=np.roll(osc(1023,.144),8430)
    else:
        if k in (35,36,41,43,45,47,48,50,65,80,83):
            f={35:46,36:53,41:72,43:115,45:152,47:137,48:187,50:263,65:72,80:33,83:49}[k]
            d=.62 if k in (35,80,83) else .128 if k in (50,65) else .184
            dur=min(d*9,4)
            y=osc(f,d,900 if k in (47,50) else 116 if k==80 else 184,2.1 if k==80 else 18 if k==47 else 67)
            y=np.tanh(y*1.84)+.31*b(2700,9400,.004)
            if k==83:y+=.42*b(230,6400,.48)
            if k==65:y=np.round(4*y)/4
        elif k in (37,38,39,40,58,66,71,72,79):
            y=.62*osc(209,.093,142,46)+b(860,12600,.12)
            if k==37:y=osc(641,.038)+osc(1690,.026)
            if k==39:y=sum(np.roll(b(830,5100,.013),i) for i in [0,515,1111,1539])+.53*b(780,7200,.126)
            if k==40:y+=.74*np.roll(y,3085)
            if k==58:y*=exp(-t*18)
            if k==66:y=np.repeat(y[::6],6)
            if k in (71,72,79):y=osc({71:1220,72:2660,79:610}[k],.021)+b(1800,7100,.011)
        elif k in (73,74,78):
            y=osc(940,.057,-631,43) if k==73 else osc(1045,.047)+np.roll(osc(1568,.154),4340) if k==74 else osc(47,.223,528,5)
        elif k in (76,77,81,82,84):
            dur=2 if k in (81,82) else 1
            y=b(920,16400,dur*.31)
            if k in (76,81,82):y=y[:int(RATE*dur)][::-1]
            if k==84:y=np.repeat(y[::5],5)*np.maximum(.0,sin(tau*12*t))**3
        else:
            dur={42:.22,44:.17,46:1.3,49:3.8,51:2.1,52:.4,53:1.6,55:.81,57:1.22,59:2.7,63:.62,64:.52,68:2.1,69:1.52,75:.53}.get(k,.21)
            f=465 if k in (51,53,59,68,69) else 820
            y=sum(osc(f*h,dur*.117,0,0.1,r.uniform(0,tau)) for h in [2.37,3.41,4.89,6.14,7.73,9.17,11.3,13.6,16.11])
            y+=b(4700 if dur<1 else 1970,16300,dur*.174)*(1.47 if k==53 else 3.62)
            if k==52:y=y[:int(RATE*dur)][::-1]
            if k==56:y=osc(511,.075)+osc(781,.058)
            if k in (54,67):y=np.repeat(y[::4],4)
            if k==64:y=sum(np.roll(y*exp(-t*35),i) for i in [0,4500,9000,13500])
    return y[:int(RATE*dur)]*(1-exp(-t[:int(RATE*dur)]*3800))
