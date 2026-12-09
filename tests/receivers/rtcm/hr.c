#include "rtklib.h"
#include <stdlib.h>
int main(int argc,char**argv){
 static rtcm_t r; FILE*fp=fopen(argv[1],"rb"); int ret,i,j; double ep[6];
 if(argc>3&&argv[3][0]!='-') traceopen("ctrace.txt"),tracelevel(atoi(argv[3]));
 init_rtcm(&r); static dgps_t dg[MAXSAT]; r.dgps=dg;
 sscanf(argv[2],"%lf/%lf/%lf/%lf/%lf/%lf",ep,ep+1,ep+2,ep+3,ep+4,ep+5); r.time=epoch2time(ep);
 int st=getenv("STREAM")!=NULL;
 for(;;){
  if(st){int c=fgetc(fp); if(c==EOF)break; ret=input_rtcm2(&r,(uint8_t)c); if(!ret)continue;}
  else {ret=input_rtcm2f(&r,fp); if(ret<-1)break; if(!ret)continue;}
  printf("R %d %ld %.9f %d %d %d\n",ret,(long)r.time.time,r.time.sec,r.seqno,r.stah,r.staid);
  if(ret==1){for(i=0;i<r.obs.n;i++){obsd_t*d=r.obs.data+i;printf("O %ld %.9f %d",(long)d->time.time,d->time.sec,d->sat);
    for(j=0;j<NFREQ+NEXOBS;j++)printf(" %.17g %.17g %.9g %.9g %d %d",d->P[j],d->L[j],d->D[j],d->SNR[j],d->LLI[j],d->code[j]);printf("\n");}}
  else if(ret==2){eph_t*e=r.nav.eph+r.ephsat-1;printf("EPH %d %d %d %d %d %d %d %d %ld %ld %ld %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g\n",
    e->sat,e->iode,e->iodc,e->sva,e->svh,e->week,e->code,e->flag,(long)e->toe.time,(long)e->toc.time,(long)e->ttr.time,e->A,e->e,e->i0,e->OMG0,e->omg,e->M0,e->deln,e->OMGd,e->idot,e->crc,e->crs,e->cuc,e->cus,e->cic,e->cis,e->toes,e->f0,e->f1,e->f2,e->tgd[0]);}
  else if(ret==5){printf("STA %.6f %.6f %.6f %.9f %.9f %.9f %.9f %d\n",r.sta.pos[0],r.sta.pos[1],r.sta.pos[2],r.sta.del[0],r.sta.del[1],r.sta.del[2],r.sta.hgt,r.sta.deltype);}
  else if(ret==6){printf("T %.17g\n",r.nav.utc_gps[4]);}
  else if(ret==7){for(i=0;i<MAXSAT;i++)if(dg[i].t0.time)printf("D %d %ld %.17g %.17g %d %.17g\n",i+1,(long)dg[i].t0.time,dg[i].prc,dg[i].rrc,dg[i].iod,dg[i].udre);}
  else if(ret==9){printf("M %s\n",r.msg);}
 }
 printf("N");for(i=0;i<100;i++)printf(" %d",r.nmsg2[i]);printf("\n");
 return 0;}
