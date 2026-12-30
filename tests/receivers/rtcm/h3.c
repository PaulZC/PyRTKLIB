#include "rtklib.h"
#include <stdlib.h>
int main(int argc,char**argv){
 static rtcm_t r; FILE*fp=fopen(argv[1],"rb"); int ret,i,j; double ep[6];
 init_rtcm(&r); r.outtype=1;
 sscanf(argv[2],"%lf/%lf/%lf/%lf/%lf/%lf",ep,ep+1,ep+2,ep+3,ep+4,ep+5); r.time=epoch2time(ep);
 if(argc>3) strcpy(r.opt,argv[3]);
 while((ret=input_rtcm3f(&r,fp))>=-1){ if(!ret)continue;
  printf("R %d %ld %.9f %s\n",ret,(long)r.time.time,r.time.sec,r.msgtype);
  if(ret==10){for(i=0;i<MAXSAT;i++){ssr_t*s=r.ssr+i; if(!s->update)continue; s->update=0;
    printf("S %d",i+1); for(j=0;j<6;j++)printf(" %ld/%.3f/%.17g/%d",(long)s->t0[j].time,s->t0[j].sec,s->udi[j],s->iod[j]);
    printf(" %d %d %d %d",s->iode,s->iodcrc,s->ura,s->refd);
    for(j=0;j<3;j++)printf(" %.17g %.17g %.17g",s->deph[j],s->ddeph[j],s->dclk[j]); printf(" %.17g %.17g %.17g",s->hrclk,s->yaw_ang,s->yaw_rate);
    for(j=0;j<MAXCODE;j++)if(s->cbias[j]!=0||s->pbias[j]!=0)printf(" c%d=%.9g/%.17g",j,s->cbias[j],s->pbias[j]); printf("\n");}
   if(!strncmp(r.msgtype,"RTCM 1264",9)||strstr(r.msgtype,"subtype=201")){vtec_t*v=&r.nav.vtec;printf("V %.17g %.17g %d %d",v->udint,v->qi,v->iod,v->nlay);for(i=0;i<4;i++)printf(" %d %d %.17g",v->nmax[i],v->mmax[i],v->hgt[i]);for(i=0;i<(int)(sizeof(v->cosC)/sizeof(double));i++)if((&v->cosC[0][0][0])[i]!=0)printf(" c%d=%.17g",i,(&v->cosC[0][0][0])[i]);for(i=0;i<(int)(sizeof(v->sinC)/sizeof(double));i++)if((&v->sinC[0][0][0])[i]!=0)printf(" s%d=%.17g",i,(&v->sinC[0][0][0])[i]);printf("\n");}}
 }
 printf("N");for(i=0;i<400;i++)printf(" %d",r.nmsg3[i]);printf("\n");return 0;}
