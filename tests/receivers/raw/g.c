#include "rtklib.h"
extern int gen_ubx(const char *msg, uint8_t *buff);
extern int gen_stq(const char *msg, uint8_t *buff);
extern int gen_nvs(const char *msg, uint8_t *buff);
int main(int argc,char**argv){char line[1024];uint8_t b[4096];int which=atoi(argv[1]);
 while(fgets(line,sizeof line,stdin)){line[strcspn(line,"\n")]=0;int n=which==0?gen_ubx(line,b):which==1?gen_stq(line,b):gen_nvs(line,b);printf("%d:",n);for(int i=0;i<n;i++)printf("%02x",b[i]);printf("\n");}}
int showmsg(const char*f,...){return 0;} void settspan(gtime_t a,gtime_t b){} void settime(gtime_t t){}
