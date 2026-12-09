#include "rtklib.h"
int showmsg(const char *f,...){ return 0;}
void settspan(gtime_t a,gtime_t b){} void settime(gtime_t t){}
int main(int argc,char**v){
 static url_t urls[1024]; char *stas[256]; char *types[4]; int i,nt=0;
 for(i=0;i<256;i++) stas[i]=malloc(1024);
 char *mode=v[1];
 for(i=4;i<argc&&nt<4;i++) types[nt++]=v[i];
 int n=dl_readurls(v[2],(const char**)types,nt,urls,1024);
 printf("nurl=%d\n",n); for(i=0;i<n;i++) printf("[%s][%s][%s]\n",urls[i].type,urls[i].path,urls[i].dir);
 int ns=dl_readstas(v[3],stas,256); printf("nsta=%d\n",ns); for(i=0;i<ns;i++) printf("<%s>\n",stas[i]);
 double ep0[]={2023,12,30,0,0,0},ep1[]={2024,1,2,6,0,0};
 gtime_t ts=epoch2time(ep0),te=epoch2time(ep1);
 if(!strcmp(mode,"exec")){ char msg[1024]; FILE*fp=fopen("log_c.txt","w");
  int s=dl_exec(ts,te,86400.0,1,3,urls,n,(const char**)stas,ns,"out_c/%Y/%n","anonymous","user@",""
   ,0,msg,fp); fclose(fp); printf("stat=%d %s\n",s,msg);
  s=dl_exec(ts,te,86400.0,1,3,urls,n,(const char**)stas,ns,"out_c/%Y/%n","anonymous","user@","",0,msg,stdout);
  printf("stat=%d %.20s\n",s,msg);}
 if(!strcmp(mode,"test")){ for(int fmt=0;fmt<3;fmt++) for(int nc=1;nc<12;nc+=5)
   dl_test(ts,te,21600.0*(fmt+1),urls,n,(const char**)stas,ns,v[4+nt-nt]?"out_c/%Y/%n":"",nc,fmt,stdout);}
 return 0;}
