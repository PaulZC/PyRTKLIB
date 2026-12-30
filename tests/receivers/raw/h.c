#include "rtklib.h"
static void pe(eph_t *e){printf("EPH %d %d %d %d %d %d %d %d %d %d %ld %.9f %ld %ld %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g\n",
 e->sat,e->iode,e->iodc,e->sva,e->svh,e->week,e->code,e->flag,e->tgd[0]!=0,e->fit!=0,(long)e->toe.time,e->toe.sec,(long)e->toc.time,(long)e->ttr.time,
 e->A,e->e,e->i0,e->OMG0,e->omg,e->M0,e->deln,e->OMGd,e->idot,e->crc,e->crs,e->cuc,e->cus,e->cic,e->cis,e->toes,e->fit,e->f0,e->f1,e->f2,e->tgd[0],e->tgd[1],e->tgd[2],e->tgd[3],e->Adot);}
static void pg(geph_t *g){printf("GEPH %d %d %d %d %d %d %d %ld %ld %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g\n",g->sat,g->iode,g->frq,g->svh,g->flags,g->sva,g->age,(long)g->toe.time,(long)g->tof.time,
 g->pos[0],g->pos[1],g->pos[2],g->vel[0],g->vel[1],g->vel[2],g->acc[0],g->acc[1],g->acc[2],g->taun,g->gamn,g->dtaun);}
extern int input_oem3f(raw_t*,FILE*);
extern int input_sbpjsonf(raw_t*,FILE*);
#include <stdlib.h>
static int input_rs(raw_t*r,int fmt,FILE*fp){int c,ret;while((c=fgetc(fp))!=EOF){if((ret=input_raw(r,fmt,(uint8_t)c)))return ret;}return -2;}
int main(int argc,char**argv){
 raw_t raw; FILE*fp=fopen(argv[1],"rb"); int fmt=atoi(argv[2]),ret,i,j,n=0;
 if(argc>3) traceopen("ctrace.txt"),tracelevel(atoi(argv[3]));
 int oem3=fmt==99?1:(fmt==98?2:0); if(oem3==1) fmt=STRFMT_OEM4; if(oem3==2) fmt=STRFMT_SBP;
 if(!init_raw(&raw,fmt)) return 1;
 if(argc>4) strcpy(raw.opt,argv[4]);
 while((ret=oem3?(oem3==2?input_sbpjsonf(&raw,fp):input_oem3f(&raw,fp)):(getenv("STREAM")?input_rs(&raw,fmt,fp):input_rawf(&raw,fmt,fp)))>=-1){
  n++;
  if(ret==0) continue;
  printf("R %d %ld %.9f\n",ret,(long)raw.time.time,raw.time.sec);
  if(ret==1){ for(i=0;i<raw.obs.n;i++){obsd_t*d=raw.obs.data+i; printf("O %ld %.9f %d %d %d",(long)d->time.time,d->time.sec,d->sat,d->rcv,d->freq);
     for(j=0;j<NFREQ+NEXOBS;j++) printf(" %.17g %.17g %.9g %.9g %d %d %.9g %.9g",d->P[j],d->L[j],d->D[j],d->SNR[j],d->LLI[j],d->code[j],d->Lstd[j],d->Pstd[j]); printf("\n");}}
  else if(ret==2){int s=raw.ephsat,prn,sys=satsys(s,&prn);
     if(sys==SYS_GLO) pg(raw.nav.geph+prn-1); else if(sys==SYS_SBS){printf("SEPH %d\n",s);} else pe(raw.nav.eph+s-1+MAXSAT*raw.ephset);}
  else if(ret==9){ printf("ION"); for(i=0;i<8;i++)printf(" %.17g",raw.nav.ion_gps[i]); for(i=0;i<8;i++)printf(" %.17g",raw.nav.utc_gps[i]);for(i=0;i<4;i++)printf(" %.17g",raw.nav.ion_gal[i]);for(i=0;i<8;i++)printf(" %.17g",raw.nav.utc_gal[i]);for(i=0;i<8;i++)printf(" %.17g",raw.nav.ion_cmp[i]);for(i=0;i<8;i++)printf(" %.17g",raw.nav.utc_cmp[i]);for(i=0;i<8;i++)printf(" %.17g",raw.nav.utc_glo[i]);printf("\n");}
  else if(ret==3){ printf("SBS %d %d %d",raw.sbsmsg.week,raw.sbsmsg.tow,raw.sbsmsg.prn); for(i=0;i<29;i++)printf(" %d",raw.sbsmsg.msg[i]); printf("\n");
   if(raw.format==STRFMT_SEPT){ sbssat_t*q=&raw.nav.sbssat; printf("SAT %d %d",q->iodp,q->nsat); for(i=0;i<q->nsat&&i<MAXSAT;i++){ sbsfcorr_t*c=&q->sat[i].fcorr; if(c->t0.time)printf(" %d:%d/%.9g/%.9g/%.9g/%d/%d",i,q->sat[i].sat,c->prc,c->rrc,c->dt,c->iodf,c->udre);} printf("\n");}}
  else if(ret==5){ printf("STA %.6f %.6f %.6f %s %s %s %d\n",raw.sta.pos[0],raw.sta.pos[1],raw.sta.pos[2],raw.sta.rectype,raw.sta.antdes,raw.sta.recsno,raw.sta.deltype);}
 }
 printf("END %d\n",n); return 0;}
int showmsg(const char*f,...){return 0;} void settspan(gtime_t a,gtime_t b){} void settime(gtime_t t){}
