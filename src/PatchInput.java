import com.android.tools.smali.dexlib2.*;
import com.android.tools.smali.dexlib2.builder.*;
import com.android.tools.smali.dexlib2.builder.instruction.*;
import com.android.tools.smali.dexlib2.iface.*;
import com.android.tools.smali.dexlib2.iface.reference.MethodReference;
import com.android.tools.smali.dexlib2.immutable.*;
import com.android.tools.smali.dexlib2.immutable.reference.*;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;
import java.io.File;
import java.util.*;

public class PatchInput {
    static final String SRC="Lcom/mediatek/tvinputservice/AbstractTvInputServiceBase$AbstractTvInputSession;";
    static final String OUTER="Lcom/mediatek/tvinputservice/AbstractTvInputServiceBase;";
    static final String CTRL="Lcom/mediatek/tvinputservice/NinoHdmiAudio;";
    static final String HW="Landroid/media/tv/TvInputManager$Hardware;";
    static final String OBJ="Ljava/lang/Object;";
    static int hooks;
    static BuilderInstruction35c call(String name,List<String> types,int a,int b,int c,int d,int e) {
        return new BuilderInstruction35c(Opcode.INVOKE_STATIC,types.size(),a,b,c,d,e,
                new ImmutableMethodReference(CTRL,name,types,"V"));
    }
    static Method change(Method m){
        String name=m.getName();
        if (!Set.of("doSetSurfaceToHardware","onSetStreamVolume","onRelease").contains(name)) return m;
        var b=new MutableMethodImplementation(m.getImplementation());
        int r=b.getRegisterCount();
        if (name.equals("doSetSurfaceToHardware")) {
            if (r!=9) throw new AssertionError(name);
            int found=0;
            for(int i=0;i<b.getInstructions().size();i++){
                var ins=b.getInstructions().get(i);
                if (!(ins instanceof BuilderInstruction35c invoke) ||
                    !(invoke.getReference() instanceof MethodReference target) ||
                    !target.getDefiningClass().equals(HW) || !target.getName().equals("setSurface")) continue;
                if (invoke.getRegisterC()!=6 || invoke.getRegisterD()!=7) throw new AssertionError("registers");
                // Entry runs before any branches in the original method, including the debug-off branch.
                found++;
            }
            if(found!=1) throw new AssertionError("setSurface");
            b.addInstruction(0,new BuilderInstruction22c(Opcode.IGET_OBJECT,2,5,new ImmutableFieldReference(SRC,"this$0",OUTER)));
            b.addInstruction(1,new BuilderInstruction22c(Opcode.IGET,3,5,new ImmutableFieldReference(SRC,"mSourceVolume","F")));
            b.addInstruction(2,call("attach",List.of(OBJ,"Landroid/content/Context;",OBJ,"Landroid/view/Surface;","F"),5,2,6,7,3));
        } else if (name.equals("onSetStreamVolume")) {
            if(r!=8) throw new AssertionError(name);
            b.addInstruction(0,call("volume",List.of(OBJ,"F"),6,7,0,0,0));
        } else {
            if(r!=8) throw new AssertionError(name);
            b.addInstruction(0,call("release",List.of(OBJ),7,0,0,0,0));
        }
        hooks++;
        return new ImmutableMethod(m.getDefiningClass(),name,m.getParameters(),m.getReturnType(),
              m.getAccessFlags(),m.getAnnotations(),m.getHiddenApiRestrictions(),b);
    }
    public static void main(String[] args) throws Exception {
        var op=Opcodes.forApi(28);
        var dex=DexFileFactory.loadDexFile(new File("input.dex"),op);
        var helper=DexFileFactory.loadDexFile(new File("helper.dex"),op);
        List<ClassDef> all=new ArrayList<>();
        for (ClassDef c:dex.getClasses()) {
            if(!c.getType().equals(SRC)){all.add(c);continue;}
            List<Method> methods=new ArrayList<>();
            for(Method m:c.getMethods()) methods.add(change(m));
            all.add(new ImmutableClassDef(c.getType(),c.getAccessFlags(),c.getSuperclass(),
                    c.getInterfaces(),c.getSourceFile(),c.getAnnotations(),c.getFields(),methods));
        }
        if(hooks!=3) throw new AssertionError("hooks="+hooks);
        for (ClassDef c:helper.getClasses()){
            if(!c.getType().startsWith(CTRL.substring(0,CTRL.length()-1))) throw new AssertionError(c.getType());
            all.add(c);
        }
        DexPool.writeTo("classes.dex",new ImmutableDexFile(op,all));
        System.out.println("Existing classes="+dex.getClasses().size()+" helpers="+helper.getClasses().size()+" hooks="+hooks);
    }
}
