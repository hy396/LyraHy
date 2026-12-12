// UnrealSharp 绑定生成器对 Lyra 自带的两个 BlueprintNativeEvent 接口方法
// 只生成了接口声明，没有在实现类的生成代码里补上方法，导致 CS0535。
// 这里用 partial class 补空实现绕开。这些函数真正的逻辑在 C++ 侧，
// C# 这层只是满足接口契约，所以方法体留空、不加任何 attribute。
//
// 对应官方 issue：https://github.com/UnrealSharp/UnrealSharp/issues/638

using UnrealSharp.Core;
using UnrealSharp.CoreUObject;
using UnrealSharp.Engine;
using UnrealSharp.GameplayTags;

namespace UnrealSharp.LyraGame;

public partial class ULyraContextEffectComponent
{
    public void AnimMotionEffect(
        FName bone,
        FGameplayTag motionEffect,
        USceneComponent staticMeshComponent,
        FVector locationOffset,
        FRotator rotationOffset,
        UAnimSequenceBase animationSequence,
        bool hitSuccess,
        FHitResult hitResult,
        FGameplayTagContainer contexts,
        FVector vFXScale,
        float audioVolume,
        float audioPitch)
    {
        // 空实现：逻辑在 C++ 的 AnimMotionEffect_Implementation 里
    }
}

public partial class ULyraTabButtonBase
{
    public void SetTabLabelInfo(FLyraTabDescriptor tabDescriptor)
    {
        // 空实现：逻辑在 C++ 的 SetTabLabelInfo_Implementation 里
    }
}
